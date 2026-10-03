"""Mapping from the raw FxEmbed ``APITweet`` dict onto the ``Tweet`` model.

This module isolates the *parsing* of the FxEmbed response envelope's raw
``tweet`` dict into the stable ``Tweet`` dataclass (R8.1, R8.2). Keeping the
mapping here — separate from the transport-only ``fxembed_client`` — means the
uncertain, schema-driven parsing lives in exactly one place and is unit-testable
against the saved spike fixtures without any network access.

The field names and shapes handled below are taken verbatim from the live
verified fixtures (``test/spike-samples/text-tweet.json`` and
``photo-tweet.json``) and the schema notes in
``test/spike-samples/fxembed-schema.md`` — not from assumptions.

This module exposes ``map_api_tweet`` (legacy envelope) and ``map_api_user``
(the ``/:screen_name`` profile envelope). The generic ``map_author`` /
``map_media`` sub-object helpers live in the leaf module ``fxembed_mappers`` and
are shared with the v2 thread mapper in ``fxembed_thread`` (DRY) because the
``author`` and ``media`` sub-objects keep the same shape across both FxEmbed
schema versions; keeping them in a leaf module avoids a circular import between
``fxembed_backend`` and ``fxembed_thread``. This module also wires the mappers to
the transport client in the ``FxEmbedBackend`` class — the login-free ``Backend``
implementation (R3, R4.1, R11.1).
"""

from collections.abc import Iterator
from typing import Any

from x_archiver.backends.base import Backend, Capability
from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.backends.fxembed_mappers import map_author, map_media
from x_archiver.backends.fxembed_thread import map_thread
from x_archiver.errors import CapabilityError
from x_archiver.models import Thread, Tweet, User


def map_api_tweet(raw: dict[str, Any]) -> Tweet:
    """Map a raw FxEmbed ``APITweet`` dict onto a ``Tweet`` dataclass (R8.2).

    ``raw`` is the ``tweet`` value from the ``{ code, message, tweet }``
    envelope (R8.1); the caller is responsible for envelope/response-code
    handling. Only the MVP-modeled fields are extracted; ``quote`` / ``poll``
    are retained verbatim as raw placeholders without full processing (R8.3).
    """
    return Tweet(
        id=raw["id"],
        url=raw["url"],
        text=raw["text"],
        created_at=raw["created_at"],
        created_timestamp=raw["created_timestamp"],
        author=map_author(raw["author"]),
        raw_text=raw.get("raw_text"),
        lang=raw.get("lang"),
        source=raw.get("source"),
        replying_to=raw.get("replying_to"),
        replying_to_status=raw.get("replying_to_status"),
        is_note_tweet=raw.get("is_note_tweet", False),
        community_note=raw.get("community_note"),
        likes=raw.get("likes", 0),
        retweets=raw.get("retweets", 0),
        replies=raw.get("replies", 0),
        views=raw.get("views"),
        bookmarks=raw.get("bookmarks", 0),
        quotes=raw.get("quotes", 0),
        possibly_sensitive=raw.get("possibly_sensitive", False),
        twitter_card=raw.get("twitter_card"),
        media=map_media(raw.get("media")),
        quote_raw=raw.get("quote"),
        poll_raw=raw.get("poll"),
    )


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

    It advertises ``{TWEET, USER_PROFILE}`` only: it has no timeline capability,
    so ``fetch_user_timeline`` fails fast with ``CapabilityError`` (R4.1) rather
    than crashing or silently returning nothing.
    """

    def __init__(self, client: FxEmbedClient | None = None) -> None:
        """Store the injected client, defaulting to a real ``FxEmbedClient``."""
        self._client = client if client is not None else FxEmbedClient()

    def capabilities(self) -> set[Capability]:
        """Login-free capabilities: single tweet + self-thread and profile (R11.1)."""
        return {Capability.TWEET, Capability.USER_PROFILE}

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

    def fetch_user_timeline(
        self, screen_name: str, limit: int | None
    ) -> Iterator[Tweet]:
        """Reject timeline fetching: login-free mode has no such capability (R4.1)."""
        raise CapabilityError(
            "timeline fetching requires Enhanced_Mode (provide --cookies cookies.json); "
            "the login-free FxEmbed backend cannot fetch a user timeline"
        )
