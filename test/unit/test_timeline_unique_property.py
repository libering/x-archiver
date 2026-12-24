"""Property test for TimelineFetcher uniqueness, bound and request minimality."""

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.fxembed_timeline import TimelineFetcher

# A small id pool makes duplicates (within and across pages) common.
_ID_POOL = [str(n) for n in range(1, 41)]

# (id, is_tombstone) per item; a page is a list of items.
_item = st.tuples(st.sampled_from(_ID_POOL), st.booleans())
_pages = st.lists(st.lists(_item, max_size=8), max_size=12)


def _status(tweet_id: str) -> dict[str, Any]:
    """Minimal valid v2 status dict accepted by ``map_v2_status``."""
    return {
        "id": tweet_id,
        "url": f"https://x.com/u/status/{tweet_id}",
        "text": f"tweet {tweet_id}",
        "created_at": "Tue Mar 21 20:50:14 +0000 2006",
        "created_timestamp": 1142974214,
        "author": {"screen_name": "u", "name": "U"},
    }


def _to_raw(page: list[tuple[str, bool]]) -> list[dict[str, Any]]:
    return [
        {"type": "tombstone", "id": tid} if tomb else _status(tid)
        for tid, tomb in page
    ]


class _FakeClient:
    """Serves ``pages`` by cursor and records the requested page indexes."""

    def __init__(self, pages: list[list[dict[str, Any]]]) -> None:
        self._pages = pages
        self.requested: list[int] = []

    def get_profile_statuses(
        self, handle: str, cursor: str | None, with_replies: bool
    ) -> dict[str, Any]:
        index = 0 if cursor is None else int(cursor[1:])
        self.requested.append(index)
        nxt = index + 1
        payload: dict[str, Any] = {"results": self._pages[index]}
        if nxt < len(self._pages):
            payload["cursor"] = {"bottom": f"c{nxt}"}
        return payload


def _oracle(
    pages: list[list[tuple[str, bool]]], limit: int
) -> tuple[list[str], int]:
    """Expected (ids, number of pages requested) from first principles."""
    expected: list[str] = []
    requested = 0
    for page in pages:
        requested += 1
        for tid, tomb in page:
            if not tomb and tid not in expected:
                expected.append(tid)
                if len(expected) == limit:
                    return expected, requested
        if not page:  # an empty page ends paging
            break
    return expected, requested


# Feature: login-free-timeline,
# Property 2: Yielded Tweets are unique, bounded, and minimal in requests
# **Validates: Requirements 1.5, 2.1, 2.3**
@settings(max_examples=200, deadline=None)
@given(pages=_pages, limit=st.integers(min_value=1, max_value=200))
def test_yielded_tweets_are_unique_bounded_and_minimal(
    pages: list[list[tuple[str, bool]]], limit: int
) -> None:
    # The first request always happens, even with no pages at all.
    served = [_to_raw(p) for p in pages] or [[]]
    client = _FakeClient(served)
    fetcher = TimelineFetcher(client, sleeper=lambda _s: None)  # type: ignore[arg-type]

    ids = [t.id for t in fetcher.iterate("u", limit)]

    expected_ids, expected_requests = _oracle(pages or [[]], limit)
    assert len(set(ids)) == len(ids)
    assert ids == expected_ids
    assert len(ids) <= limit
    assert client.requested == list(range(expected_requests))
