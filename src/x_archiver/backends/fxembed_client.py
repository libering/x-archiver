"""Thin httpx wrapper for the login-free FxEmbed API (R3, R9).

This module is a *transport* concern only: it performs the login-free FxEmbed
calls (thread, profile, timeline page), always sends the mandatory identifying
User-Agent (R3.4), and centralizes response-code handling so every fetch fails fast with a precise,
loggable exception (R9). It intentionally does NOT map the raw ``tweet`` dict
onto the ``Tweet`` dataclass — that parsing lives in ``fxembed_thread`` so the
uncertain schema mapping stays isolated from the stable transport layer.

Response-code handling (R9) is centralized in ``_raise_for_code`` per the
design table:

======================================  ==============================
code / message                          Action
======================================  ==============================
200 OK                                  return parsed response (R9.1)
401 PRIVATE_TWEET                       raise ``PrivateTweetError`` (R9.2)
404 NOT_FOUND                           raise ``TweetNotFoundError`` (R9.3)
500 API_FAIL                            raise ``ApiFailureError`` (R9.4)
404 + ``tweet`` None / ``tombstone``    raise ``DeletedTweetError`` (R9.5)
======================================  ==============================

The deleted case (R9.5) is checked *before* the generic 404 case so a deleted
tweet is reported as deletion rather than a plain "not found".
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from x_archiver.errors import (
    ApiFailureError,
    DeletedTweetError,
    PrivateTweetError,
    RateLimitedError,
    TweetNotFoundError,
    UnavailableTweetError,
    UpstreamUnavailableError,
)

# An identifying User-Agent is MANDATORY on every request to the API (R3.4):
# the Archive Team wants to be a well-behaved, attributable client.
USER_AGENT = "x-archiver/0.1 (+https://wiki.archiveteam.org)"


# The profile endpoint intermittently answers 404 for accounts that exist (seen
# live: 4 of 6 requests for one account), so a 404 is retried a few times
# before it is believed. The tweet endpoints were stable and are not retried.
PROFILE_404_RETRIES = 3
PROFILE_RETRY_DELAY_S = 1.5

# HTTP 429 is retried with exponential backoff: 2 s, 4 s, 8 s, then give up.
RATE_LIMIT_RETRIES = 3
RATE_LIMIT_BASE_DELAY_S = 2.0


@dataclass
class FxEmbedResponse:
    """The FxEmbed top-level response envelope ``{ code, message, tweet }``.

    ``tweet`` is the raw ``APITweet`` dict, or ``None`` / a ``tombstone``
    placeholder object for a deleted tweet (R9.5). Mapping the raw dict onto
    the ``Tweet`` dataclass is the backend's job, not the client's.
    """

    code: int  # 200 / 401 / 404 / 500
    message: str  # OK / PRIVATE_TWEET / NOT_FOUND / API_FAIL
    tweet: dict | None


class FxEmbedClient:
    """Login-free HTTP client for ``api.fxtwitter.com`` (R3, R9).

    Accepts an optional pre-built ``httpx.Client`` so tests can inject a client
    backed by ``httpx.MockTransport`` and production can rely on the default.
    The identifying User-Agent (R3.4) is applied to whichever client is used.
    """

    BASE = "https://api.fxtwitter.com"

    def __init__(
        self,
        client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        """Build the client, ensuring the identifying User-Agent is set.

        A provided client keeps its own configuration but always has the
        mandatory User-Agent header applied (R3.4); the default client is
        created with that header and the API base URL.
        """
        self._sleep = sleeper
        if client is None:
            self._client = httpx.Client(
                base_url=self.BASE,
                headers={"User-Agent": USER_AGENT},
                timeout=30.0,
            )
        else:
            client.headers["User-Agent"] = USER_AGENT
            self._client = client

    def get_thread_v2(self, tweet_id: str) -> dict:
        """Fetch a tweet + author self-thread via the v2 route (R3.2).

        Endpoint correction (8.1 probe): the real multi-tweet self-thread
        container is exposed by ``GET /2/thread/:id``, NOT the legacy
        ``/status/:id/thread`` route (which discards the array). The v2
        envelope is ``{ status, thread, author, code }`` — a DIFFERENT shape
        from ``FxEmbedResponse`` (no top-level ``message``; ``thread`` is the
        self-thread array). Because ``map_thread`` consumes this raw dict
        directly, the raw JSON is returned as-is rather than forced into the
        status-only envelope. Non-2xx responses fail fast via
        ``httpx.Response.raise_for_status``.
        """
        payload = self._request(f"/2/thread/{tweet_id}")
        # The v2 envelope carries the focal tweet under "status" (null when the
        # tweet is deleted), so reuse the shared code mapping by presenting it
        # in the legacy FxEmbedResponse shape.
        self._raise_for_code(
            FxEmbedResponse(
                code=payload.get("code", 200),
                message=payload.get("message", ""),
                tweet=payload.get("status"),
            )
        )
        return payload

    def get_user(self, screen_name: str) -> dict:
        """Fetch a user profile via ``/:screen_name`` (R3.3).

        The profile endpoint returns a different envelope from the status
        endpoints, so the raw JSON dict is returned for the backend to map.
        Non-2xx responses fail fast via ``httpx.Response.raise_for_status``.
        """
        payload = self._request_retrying_404(f"/{screen_name}", None)
        code = payload["code"]
        if code == 404:
            raise ApiFailureError(
                f"user {screen_name!r} not found after {PROFILE_404_RETRIES} retries; "
                "the account may not exist or be suspended, or FxEmbed is unstable"
            )
        if code != 200:
            raise ApiFailureError(f"FxEmbed returned code {code} for user {screen_name!r}")
        return payload

    def get_profile_statuses(self, handle: str, cursor: str | None, with_replies: bool) -> dict:
        """Fetch one timeline page via ``/2/profile/:handle/statuses``.

        ``cursor`` is sent only when not None and ``with_replies=true`` only
        when requested. Every page retries the endpoint's intermittent 404
        (seen live on a later page, not only the first).
        The raw payload is returned for the timeline fetcher to map.
        """
        path = f"/2/profile/{handle}/statuses"
        params: dict[str, str] = {}
        if cursor is not None:
            params["cursor"] = cursor
        if with_replies:
            params["with_replies"] = "true"
        payload = self._request_retrying_404(path, params or None)
        code = payload["code"]
        if code != 200:
            raise ApiFailureError(f"FxEmbed returned code {code} for timeline of {handle!r}")
        return payload

    def _request_retrying_404(self, path: str, params: dict | None) -> dict:
        """GET ``path``, retrying a body ``code`` of 404 a few times.

        The profile endpoints intermittently answer 404 for existing accounts,
        so a 404 is only believed after ``PROFILE_404_RETRIES`` retries with a
        linearly growing delay. The last payload is returned either way.
        """
        payload = self._request(path, params)
        for attempt in range(1, PROFILE_404_RETRIES + 1):
            if payload["code"] != 404:
                break
            self._sleep(PROFILE_RETRY_DELAY_S * attempt)
            payload = self._request(path, params)
        return payload

    def _request(self, path: str, params: dict[str, str] | None = None) -> dict:
        """GET ``path`` and return its JSON object, or fail fast (R10.1).

        FxEmbed reports errors in a JSON body that carries the real status
        code, so a 4xx HTTP status other than 429 is not raised here; callers
        map the body's ``code``. HTTP 429 is retried with exponential backoff
        and then raised as ``RateLimitedError``; HTTP 5xx, an unreachable or
        slow service, or a body that is not a JSON object raises
        ``UpstreamUnavailableError`` so callers can tell "FxEmbed is down"
        apart from a definitive answer about the tweet.
        """
        unavailable = f"FxEmbed unavailable; login-free path cannot proceed ({path})"
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError as error:
                raise UpstreamUnavailableError(unavailable) from error
            if response.status_code != 429:
                break
            if attempt == RATE_LIMIT_RETRIES:
                raise RateLimitedError(
                    f"FxEmbed rate limited (HTTP 429) after {RATE_LIMIT_RETRIES} retries ({path})"
                )
            self._sleep(RATE_LIMIT_BASE_DELAY_S * 2**attempt)
        if response.status_code >= 500:
            raise UpstreamUnavailableError(f"FxEmbed HTTP {response.status_code} ({path})")
        try:
            payload = response.json()
        except ValueError as error:
            raise UpstreamUnavailableError(unavailable) from error
        if not isinstance(payload, dict):
            raise UpstreamUnavailableError(unavailable)
        # A body without its own code falls back to the HTTP status.
        payload.setdefault("code", response.status_code)
        return payload

    @staticmethod
    def _raise_for_code(response: FxEmbedResponse) -> None:
        """Map an FxEmbed response code to a fail-fast exception (R9).

        The deleted-tweet case (R9.5) is checked before the generic 404 so a
        tombstone / null tweet is reported as deletion, not a plain not-found.
        """
        # A tombstone says why the tweet cannot be shown; trust its ``reason``
        # over the HTTP code (a private tweet came back as 404, not 401).
        if _is_tombstone(response.tweet):
            _raise_for_tombstone(response.tweet)

        if response.code == 200:
            return  # successful fetch (R9.1)

        if response.code == 401:
            raise PrivateTweetError(f"tweet is private (401 {response.message})")  # R9.2

        if response.code == 404:
            if _is_deleted(response.tweet):
                raise DeletedTweetError(
                    f"tweet is deleted or does not exist (404 {response.message})"
                )  # R9.5
            raise TweetNotFoundError(f"tweet not found (404 {response.message})")  # R9.3

        if response.code == 500:
            raise UpstreamUnavailableError(f"upstream API failure (500 {response.message})")  # R9.4

        # Any other code is an unexpected upstream state; fail fast, no masking.
        raise ApiFailureError(
            f"unexpected FxEmbed response code {response.code} ({response.message})"
        )


def _is_deleted(tweet: dict | None) -> bool:
    """Return True when a 404 carries no tweet at all (deleted or never existed)."""
    return tweet is None


def _is_tombstone(tweet: dict | None) -> bool:
    """Return True for an FxEmbed tombstone placeholder."""
    return isinstance(tweet, dict) and tweet.get("type") == "tombstone"


def _raise_for_tombstone(tombstone: dict) -> None:
    """Raise the error that matches a tombstone's ``reason``.

    ``private`` -> ``PrivateTweetError``, ``deleted`` -> ``DeletedTweetError``,
    anything else (``suspended``, ``unavailable`` or an unknown reason) ->
    ``UnavailableTweetError``. The API's own message is kept in the text.
    """
    reason = tombstone.get("reason") or "unknown"
    detail = tombstone.get("message") or ""
    if reason == "private":
        raise PrivateTweetError(
            f"tweet is from a private (protected) account; this login-free tool "
            f"cannot read it ({detail})"
        )
    if reason == "deleted":
        raise DeletedTweetError(f"tweet was deleted ({detail})")
    raise UnavailableTweetError(f"tweet is unavailable (reason: {reason}; {detail})")
