"""TimelineFetcher paging: follows cursor.bottom and stops correctly.

Validates: Requirements 1.3, 1.4, 6.1
"""

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.fxembed_timeline import TimelineFetcher

ID_POOL = [str(100 + n) for n in range(15)]  # small pool so duplicates occur


def _item(item_id: str) -> dict[str, Any]:
    return {
        "id": item_id,
        "url": f"https://x.com/jack/status/{item_id}",
        "text": "t",
        "created_at": "Tue Mar 21 20:50:14 +0000 2006",
        "created_timestamp": 1142974214,
        "author": {"screen_name": "jack", "name": "jack"},
        "media": {},
    }


class _FakeClient:
    """Records every call; only get_profile_statuses exists, so any other
    route (thread/status) would raise AttributeError."""

    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self._pages = pages
        self.calls: list[tuple[str, str | None, bool]] = []

    def get_profile_statuses(
        self, handle: str, cursor: str | None, with_replies: bool
    ) -> dict[str, Any]:
        self.calls.append((handle, cursor, with_replies))
        index = len(self.calls) - 1
        if index < len(self._pages):
            return self._pages[index]
        return {"code": 200, "results": [], "cursor": {}}


_page = st.tuples(
    st.lists(st.sampled_from(ID_POOL), min_size=0, max_size=30),
    st.one_of(st.none(), st.text(min_size=1, max_size=8)),
    st.booleans(),  # True: cursor key absent entirely when bottom is None
)


def _build(raw: list[tuple[list[str], str | None, bool]]) -> list[dict[str, Any]]:
    pages = []
    for ids, bottom, drop_cursor in raw:
        page: dict[str, Any] = {"code": 200, "results": [_item(i) for i in ids]}
        if bottom is not None:
            page["cursor"] = {"bottom": bottom}
        elif not drop_cursor:
            page["cursor"] = {}
        pages.append(page)
    return pages


def _expected_calls(pages: list[dict[str, Any]]) -> int:
    for index, page in enumerate(pages):
        if not (page.get("cursor") or {}).get("bottom") or not page["results"]:
            return index + 1
    return len(pages) + 1  # fetcher asks for one more page past the script


# Feature: login-free-timeline, Property 1: Paging follows the cursor and stops correctly
@settings(max_examples=200, deadline=None)
@given(raw=st.lists(_page, min_size=0, max_size=8))
def test_paging_follows_cursor_and_stops_correctly(raw) -> None:
    pages = _build(raw)
    client = _FakeClient(pages)
    sleeps: list[float] = []
    fetcher = TimelineFetcher(client, sleeper=sleeps.append)  # type: ignore[arg-type]

    list(fetcher.iterate("jack", None))

    assert len(client.calls) == _expected_calls(pages)
    assert client.calls[0][1] is None
    for n in range(1, len(client.calls)):
        assert client.calls[n][1] == pages[n - 1]["cursor"]["bottom"]
    assert all(call[0] == "jack" for call in client.calls)
