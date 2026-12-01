"""Enhanced, cookie-based timeline backend built on twscrape (R5, R6).

HIGH RISK / EXPERIMENTAL. This is the enhanced path the design flagged as
UNVERIFIED: twscrape needs a real disposable-account cookie we do not have, so
the concrete twscrape wiring here is experimental and has not been exercised
against the live network. It is structured so the risky pieces are isolated and
independently unit-testable WITHOUT twscrape or a network:

* ``twscrape`` is imported LAZILY inside methods (never at module import), so the
  module imports cleanly even if twscrape is absent and tests can inject a fake.
* The twscrape API client is INJECTABLE via the ``api`` constructor parameter, so
  tests drive it with a fake that never touches the network.
* Cookie parsing + validation is a separate, pure function
  (``_load_cookie_fields``) that raises ``MissingCookieError`` (R5.3) and is
  testable on its own.
* The twscrape -> ``Tweet`` mapping lives in the sibling ``twscrape_mapper``.

READ-ONLY invariant (R6.6): this backend only READS a user's timeline. It never
calls any like / follow / retweet / post operation, and the cookies are used
read-only. No such call exists anywhere in this module.

Capabilities: ``{USER_TIMELINE}`` only. Per the design, single-tweet and profile
fetching belong to the login-free FxEmbed backend, so ``fetch_tweet`` and
``fetch_user_profile`` fail fast with ``CapabilityError``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from x_archiver.backends.backoff import BackoffPolicy
from x_archiver.backends.base import Backend, Capability
from x_archiver.backends.twscrape_mapper import map_twscrape_tweet
from x_archiver.errors import CapabilityError, MissingCookieError
from x_archiver.models import Thread, Tweet, User

# The two cookies twscrape requires for a read-only authenticated session (R5.2).
_REQUIRED_COOKIES = ("auth_token", "ct0")
# Synthetic local account name; twscrape keys accounts by username in its pool.
_ACCOUNT_USERNAME = "x_archiver_cookie_account"


def _load_cookie_fields(cookies_path: str) -> tuple[str, str]:
    """Load and validate the read-only ``auth_token`` + ``ct0`` cookies (R5.2, R5.3).

    Parses ``cookies.json`` and returns ``(auth_token, ct0)``. Two on-disk shapes
    are accepted: a flat ``{"auth_token": ..., "ct0": ...}`` mapping, or a browser
    export list of ``{"name": ..., "value": ...}`` cookie entries. If either
    required cookie is absent or empty, raises ``MissingCookieError`` (R5.3) so the
    enhanced path fails fast rather than attempting a password login (R5.4).

    This is a pure, side-effect-light function (only reads the file) kept separate
    from the twscrape wiring so it is unit-testable without twscrape installed.
    """
    path = Path(cookies_path)
    if not path.is_file():
        raise MissingCookieError(f"cookies file not found: {cookies_path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        # Do NOT interpolate ``error`` into the message: a JSON decode error can
        # echo a fragment of the file, which may contain the cookie values. Report
        # only the path; the original cause is still chained via ``from error``.
        raise MissingCookieError(
            f"cannot read or parse cookies file: {cookies_path}"
        ) from error

    jar = _normalize_cookie_jar(data)
    missing = [name for name in _REQUIRED_COOKIES if not jar.get(name)]
    if missing:
        raise MissingCookieError(
            "cookies.json must contain read-only "
            f"{' and '.join(_REQUIRED_COOKIES)}; missing: {', '.join(missing)}"
        )
    return jar["auth_token"], jar["ct0"]


def _normalize_cookie_jar(data: Any) -> dict[str, str]:
    """Normalize either supported cookies.json shape into a name->value dict.

    Accepts a flat mapping or a browser-export list of ``{name, value}`` entries.
    Any other shape yields an empty jar, which makes the caller raise
    ``MissingCookieError`` (fail-fast, no silent fallback).
    """
    if isinstance(data, dict):
        return {str(k): str(v) for k, v in data.items() if isinstance(v, str | int)}
    if isinstance(data, list):
        jar: dict[str, str] = {}
        for entry in data:
            if isinstance(entry, dict) and "name" in entry and "value" in entry:
                jar[str(entry["name"])] = str(entry["value"])
        return jar
    return {}


def _cookie_header(auth_token: str, ct0: str) -> str:
    """Build the twscrape cookie string from the two read-only cookies."""
    return f"auth_token={auth_token}; ct0={ct0}"


class TwscrapeBackend(Backend):
    """Enhanced timeline ``Backend`` over twscrape with Backoff_Protection (R5, R6).

    Loads read-only cookies (``auth_token`` + ``ct0``) at construction; there is
    NO password login (R5.4). The twscrape API client is injectable so unit tests
    supply a fake and never hit the network; when not injected, a real client is
    built lazily on first use (experimental / unverified).
    """

    def __init__(
        self,
        cookies_path: str,
        backoff: BackoffPolicy,
        api: Any | None = None,
    ) -> None:
        """Validate cookies up front and store the (optional injected) api client.

        ``_load_cookie_fields`` runs here so a missing ``auth_token`` / ``ct0``
        fails fast with ``MissingCookieError`` (R5.3) at construction, before any
        network work is attempted.
        """
        self._auth_token, self._ct0 = _load_cookie_fields(cookies_path)
        self._backoff = backoff
        self._api = api  # injected fake in tests; built lazily otherwise.
        # Items skipped during the last timeline fetch, as (item id, reason).
        # Exposed so the orchestrator can report them (R10.2, R10.3).
        self.item_failures: list[tuple[str, str]] = []

    def capabilities(self) -> set[Capability]:
        """Enhanced capability set: timeline only (R11.1)."""
        return {Capability.USER_TIMELINE}

    def fetch_tweet(self, tweet_id: str) -> Thread:
        """Reject single-tweet fetch: that is the login-free backend's job (R4.1)."""
        raise CapabilityError(
            "the enhanced twscrape backend is timeline-only; use the login-free "
            "FxEmbed backend to fetch a single tweet"
        )

    def fetch_user_profile(self, screen_name: str) -> User:
        """Reject profile fetch: that is the login-free backend's job (R4.1)."""
        raise CapabilityError(
            "the enhanced twscrape backend is timeline-only; use the login-free "
            "FxEmbed backend to fetch a user profile"
        )

    def fetch_user_timeline(
        self, screen_name: str, limit: int | None
    ) -> Iterator[Tweet]:
        """Yield mapped timeline tweets for ``screen_name`` (R5.1, R6).

        Applies ``BackoffPolicy`` before each request, maps every twscrape tweet
        via ``map_twscrape_tweet``, honors ``limit``, and stops early per
        ``BackoffPolicy.should_stop``. READ-ONLY: only ``user_by_login`` and
        ``user_tweets`` (both reads) are ever called (R6.6).

        The ``Backend`` contract is synchronous, but twscrape's ``user_tweets`` is
        an async generator, so the async traversal is collected into a list on a
        private event loop and re-yielded synchronously. ``limit`` bounds the
        collection so this never buffers an unbounded timeline.
        """
        tweets = asyncio.run(self._collect_timeline(screen_name, limit))
        yield from tweets

    async def _collect_timeline(
        self, screen_name: str, limit: int | None
    ) -> list[Tweet]:
        """Drive twscrape asynchronously and return mapped tweets (R5.1, R6).

        Resolves the numeric user id (a read), then walks ``user_tweets``. The
        backoff delay is applied before each yielded item, the early-stop check
        runs against the empty-page counter, and mapping is delegated to the
        sibling mapper. All twscrape access is READ-ONLY (R6.6).
        """
        api = self._ensure_api()
        collected: list[Tweet] = []
        self.item_failures = []

        user = await api.user_by_login(screen_name)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            return collected

        empty_pages = 0
        async for obj in _aiter(api.user_tweets(uid, limit=limit if limit else -1)):
            if self._backoff.should_stop(empty_pages, error_rate=0.0):
                break
            self._backoff.sleep_before_request()
            try:
                collected.append(map_twscrape_tweet(obj))
            except Exception as error:  # noqa: BLE001 - record and continue (R10.2)
                item_id = str(getattr(obj, "id_str", None) or getattr(obj, "id", "?"))
                self.item_failures.append((item_id, str(error)))
                continue
            if limit is not None and len(collected) >= limit:
                break
        return collected

    def _ensure_api(self) -> Any:
        """Return the injected api, or lazily build a real twscrape one (R5.4).

        Importing twscrape and building an ``AccountsPool`` seeded with the
        read-only cookie is done here (never at module import) so the module is
        import-safe without twscrape and so tests can bypass this entirely by
        injecting ``api``. This concrete wiring is EXPERIMENTAL / UNVERIFIED:
        it uses cookies only, never a password (R5.4).
        """
        if self._api is not None:
            return self._api
        self._api = self._build_real_api()
        return self._api

    def _build_real_api(self) -> Any:
        """Build a real twscrape ``API`` from the read-only cookie (experimental).

        Lazily imports twscrape and adds a single cookie-only account to the pool.
        No password login is performed (R5.4); only the ``auth_token`` + ``ct0``
        cookies are used. This path is unverified pending a disposable-account
        cookie; the login-free FxEmbed backend remains the demonstrable core.
        """
        from twscrape import API  # lazy import (R: import-safe without twscrape)

        api = API()
        cookies = _cookie_header(self._auth_token, self._ct0)
        # add_account_cookies stores a cookie-only, read-only account (no password).
        asyncio.run(api.pool.add_account_cookies(_ACCOUNT_USERNAME, cookies))
        return api


async def _aiter(source: Any) -> Any:
    """Adapt twscrape's async generator to a uniform ``async for`` source.

    twscrape's ``user_tweets`` returns an async generator; a fake api in tests
    may return an async generator, an async iterator, or a plain iterable of
    objects. This normalizes all of them so ``_collect_timeline`` stays simple
    and test doubles need not replicate the exact async-generator protocol.
    """
    if hasattr(source, "__aiter__"):
        async for item in source:
            yield item
        return
    for item in source:
        yield item
