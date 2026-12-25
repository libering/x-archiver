"""Login-free profile timeline mapping over the FxEmbed ``/2/profile/:handle/statuses`` route.

A timeline item has the v2 status shape plus an optional ``reposted_by`` object
(``{id, name, screen_name, avatar_url, url}``). For a Repost, ``author`` is the
original poster, so the reposting account is kept in ``Tweet.reposted_by``.
"""

import dataclasses
import random
import time
from collections.abc import Callable, Iterator
from typing import Any

from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.backends.fxembed_mappers import is_tombstone
from x_archiver.backends.fxembed_thread import map_v2_status
from x_archiver.errors import ArchiverError
from x_archiver.models import Tweet

DEFAULT_TIMELINE_LIMIT = 100
PAGE_DELAY_RANGE_S = (1.0, 3.0)


def map_timeline_item(item: dict[str, Any]) -> Tweet:
    """Map one timeline item onto a ``Tweet`` (R1.6, R4.1, R4.2).

    Reuses ``map_v2_status`` so media, quotes and cards map identically to the
    thread route; only ``reposted_by`` is added.
    """
    reposter = item.get("reposted_by")
    reposted_by = reposter["screen_name"] if reposter else None
    return dataclasses.replace(map_v2_status(item), reposted_by=reposted_by)


class TimelineFetcher:
    """Page through ``/2/profile/:handle/statuses`` following ``cursor.bottom``.

    A generator, so one request is in flight at a time (R5.1). It never calls a
    thread route (R6.1).
    """

    def __init__(
        self,
        client: FxEmbedClient,
        with_replies: bool = False,
        sleeper: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._client = client
        self._with_replies = with_replies
        self._sleeper = sleeper
        self._rng = rng or random.Random()
        # (marker, reason) of a failed later page (R5.5).
        self.failures: list[tuple[str, str]] = []

    def iterate(self, handle: str, limit: int | None) -> Iterator[Tweet]:
        """Yield new Tweets page by page until limit, no cursor, or empty page."""
        remaining = limit or DEFAULT_TIMELINE_LIMIT
        seen: set[str] = set()
        cursor: str | None = None
        page = 0
        self.failures = []
        while True:
            payload = self._request_page(handle, cursor, page)
            if payload is None:
                return
            results = payload.get("results") or []
            for item in results:
                if is_tombstone(item) or item["id"] in seen:
                    continue
                seen.add(item["id"])
                yield map_timeline_item(item)
                remaining -= 1
                if remaining == 0:
                    return
            cursor = (payload.get("cursor") or {}).get("bottom")
            if not cursor or not results:
                return
            self._sleeper(self._rng.uniform(*PAGE_DELAY_RANGE_S))
            page += 1

    def _request_page(self, handle: str, cursor: str | None, page: int) -> dict[str, Any] | None:
        """Fetch one page; a first-page error propagates (R5.6), a later one is
        recorded in ``failures`` and yields ``None`` to stop paging (R5.5)."""
        try:
            return self._client.get_profile_statuses(handle, cursor, self._with_replies)
        except ArchiverError as error:
            if page == 0:
                raise
            self.failures.append((f"page[{page}]", str(error)))
            return None
