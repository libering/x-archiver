"""Backend wrapper that falls back to the syndication endpoint (R8.1, R8.2).

Only ``fetch_tweet`` can fall back, and only when FxEmbed itself is failing
(``UpstreamUnavailableError``). Definitive answers such as a private, deleted
or missing tweet are re-raised untouched, because another source would not
change them. Profile and timeline calls go to the primary only (R8.8, R10.1):
the syndication endpoint cannot serve them.
"""

import logging
from collections.abc import Iterator

from x_archiver.backends.base import Backend, Capability
from x_archiver.backends.fxembed_backend import FxEmbedBackend
from x_archiver.backends.syndication_client import SyndicationClient
from x_archiver.errors import (
    ApiFailureError,
    ArchiverError,
    UpstreamUnavailableError,
)
from x_archiver.models import Thread, Tweet, User

log = logging.getLogger(__name__)


class FallbackBackend(Backend):
    """Wrap ``FxEmbedBackend`` and retry a single tweet via syndication."""

    def __init__(
        self,
        primary: FxEmbedBackend,
        fallback: SyndicationClient | None = None,
    ) -> None:
        """Store the primary backend; default to a real ``SyndicationClient``."""
        self._primary = primary
        self._fallback = fallback if fallback is not None else SyndicationClient()

    def capabilities(self) -> set[Capability]:
        """Same capabilities as the primary (R8.8)."""
        return self._primary.capabilities()

    def fetch_tweet(self, tweet_id: str) -> Thread:
        """Fetch via FxEmbed; on ``UpstreamUnavailableError`` use syndication."""
        try:
            return self._primary.fetch_tweet(tweet_id)
        except UpstreamUnavailableError as primary_error:
            log.warning("FxEmbed failed (%s); trying the syndication endpoint", primary_error)
            try:
                tweet = self._fallback.fetch_tweet(tweet_id)
            except ArchiverError as fallback_error:
                raise ApiFailureError(
                    f"FxEmbed failed ({primary_error}); syndication also failed ({fallback_error})"
                ) from fallback_error
            log.warning(
                "archived tweet %s from syndication; its thread was not fetched",
                tweet_id,
            )
            return Thread(root=tweet)

    def fetch_user_profile(self, screen_name: str) -> User:
        """Delegate to the primary only (R10.1)."""
        return self._primary.fetch_user_profile(screen_name)

    def fetch_user_timeline(self, screen_name: str, limit: int | None) -> Iterator[Tweet]:
        """Delegate to the primary only (R10.1)."""
        return self._primary.fetch_user_timeline(screen_name, limit)

    @property
    def item_failures(self) -> list[tuple[str, str]]:
        """The primary's skipped-item failures, or empty if it records none."""
        return getattr(self._primary, "item_failures", [])
