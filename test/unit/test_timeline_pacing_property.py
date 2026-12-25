"""Property test for TimelineFetcher page pacing (login-free-timeline)."""

import random
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.fxembed_timeline import TimelineFetcher


def _item(tweet_id: str) -> dict[str, Any]:
    return {
        "id": tweet_id,
        "url": f"https://x.com/u/status/{tweet_id}",
        "text": "t",
        "created_at": "Mon Jan 01 00:00:00 +0000 2024",
        "created_timestamp": 1704067200,
        "author": {"screen_name": "u", "name": "U"},
    }


class _ChainClient:
    """Serves ``pages`` pages chained via cursor.bottom, one item per page."""

    def __init__(self, pages: int) -> None:
        self._pages = pages

    def get_profile_statuses(
        self, handle: str, cursor: str | None, with_replies: bool
    ) -> dict[str, Any]:
        index = int(cursor) if cursor else 0
        payload: dict[str, Any] = {"results": [_item(str(index + 1))]}
        if index + 1 < self._pages:
            payload["cursor"] = {"bottom": str(index + 1)}
        return payload


# Feature: login-free-timeline, Property 3: Pacing delay stays in range
# **Validates: Requirements 5.2**
@settings(max_examples=100)
@given(pages=st.integers(min_value=1, max_value=30), seed=st.integers())
def test_pacing_delay_stays_in_range(pages: int, seed: int) -> None:
    sleeps: list[float] = []
    fetcher = TimelineFetcher(
        _ChainClient(pages),  # type: ignore[arg-type]
        sleeper=sleeps.append,
        rng=random.Random(seed),
    )
    tweets = list(fetcher.iterate("u", limit=1000))

    assert len(tweets) == pages
    assert len(sleeps) == pages - 1
    assert all(1.0 <= delay <= 3.0 for delay in sleeps)
