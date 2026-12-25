"""Login-free ``Backend`` over the FxEmbed API, plus the profile mapper.

``map_api_user`` maps the ``/:screen_name`` profile envelope onto ``User``;
``FxEmbedBackend`` wires the transport client to the thread mapper
(``fxembed_thread``), the profile mapper and the timeline fetcher (R3, R4.1,
R11.1). The shared author/media helpers live in ``fxembed_mappers``.
"""

from collections.abc import Iterator
from typing import Any

from x_archiver.backends.base import Backend, Capability
from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.backends.fxembed_thread import map_thread
from x_archiver.backends.fxembed_timeline import TimelineFetcher
from x_archiver.models import Thread, Tweet, User


def map_api_user(raw: dict[str, Any]) -> User:
    """Map a raw FxEmbed profile ``user`` dict onto a ``User`` (R3.3).

    ``raw`` is the ``user`` value from the ``/:screen_name`` envelope
    ``{ code, message, user }``; the caller handles the envelope. This profile
    object is richer than the tweet-embedded author (it carries ``following``,
    ``tweets``, ``media_count``, ``location``, ``joined``, ``website``), yet it
    shares the nested ``verification { verified, type }`` shape, so verification
    is read the same way as in ``map_author``. Fields beyond the MVP model
    (``website``, ``raw_description``) are intentionally left unmapped (R8.3).
    """
    verification = raw.get("verification") or {}
    return User(
        screen_name=raw["screen_name"],
        name=raw["name"],
        id=raw.get("id"),
        followers=raw.get("followers"),
        following=raw.get("following"),
        tweets=raw.get("tweets"),
        media_count=raw.get("media_count"),
        description=raw.get("description"),
        location=raw.get("location"),
        joined=raw.get("joined"),
        protected=raw.get("protected", False),
        verified=verification.get("verified", False),
        avatar_url=raw.get("avatar_url"),
        banner_url=raw.get("banner_url"),
    )


class FxEmbedBackend(Backend):
    """Login-free ``Backend`` over the FxEmbed API (R3, R4.1, R11.1).

    Wires the transport-only ``FxEmbedClient`` to the schema mappers: tweet +
    self-thread via the v2 thread route + ``map_thread`` (R3.1, R3.2), and the
    user profile via ``get_user`` + ``map_api_user`` (R3.3). The client is
    injected so tests can drive it with a mocked transport and no network.

    It advertises ``{TWEET, USER_PROFILE, USER_TIMELINE}``: the timeline is
    paged by an injected ``TimelineFetcher`` over the login-free
    ``/2/profile/:handle/statuses`` route (R1.1, R1.2). Failures of later pages
    are exposed via ``item_failures`` (R3.2).
    """

    def __init__(
        self,
        client: FxEmbedClient | None = None,
        with_replies: bool = False,
        timeline: TimelineFetcher | None = None,
    ) -> None:
        """Store the injected client (default real) and timeline fetcher."""
        self._client = client if client is not None else FxEmbedClient()
        self._timeline = (
            timeline
            if timeline is not None
            else TimelineFetcher(self._client, with_replies=with_replies)
        )

    @property
    def item_failures(self) -> list[tuple[str, str]]:
        """``(marker, reason)`` pairs of timeline pages that failed (R3.2)."""
        return self._timeline.failures

    def capabilities(self) -> set[Capability]:
        """Login-free capabilities: tweet + self-thread, profile, timeline."""
        return {Capability.TWEET, Capability.USER_PROFILE, Capability.USER_TIMELINE}

    def fetch_tweet(self, tweet_id: str) -> Thread:
        """Fetch a tweet and its author self-thread (R3.1, R3.2).

        Uses the v2 thread route (the legacy ``/thread`` route discards the
        self-thread array); ``map_thread`` handles both the single-tweet and
        multi-tweet cases, so a lone tweet yields a ``Thread`` with an empty
        ``tweets`` list.
        """
        raw = self._client.get_thread_v2(tweet_id)
        return map_thread(raw)

    def fetch_user_profile(self, screen_name: str) -> User:
        """Fetch and map a user profile via ``/:screen_name`` (R3.3)."""
        payload = self._client.get_user(screen_name)
        return map_api_user(payload["user"])

    def fetch_user_timeline(self, screen_name: str, limit: int | None) -> Iterator[Tweet]:
        """Page the user's timeline login-free via the injected fetcher (R1.1)."""
        return self._timeline.iterate(screen_name, limit)
