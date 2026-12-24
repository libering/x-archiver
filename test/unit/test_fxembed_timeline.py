"""Example tests for ``TimelineFetcher`` and ``map_timeline_item`` (R1.6, 2.2, 4.1, 4.2, 5.5)."""

import dataclasses
import json
import random
from pathlib import Path

import pytest

from x_archiver.backends.fxembed_thread import map_v2_status
from x_archiver.backends.fxembed_timeline import (
    DEFAULT_TIMELINE_LIMIT,
    TimelineFetcher,
    map_timeline_item,
)
from x_archiver.errors import ApiFailureError

SAMPLES = Path(__file__).resolve().parent.parent / "spike-samples"
REPOST_WITH_PHOTOS_ID = "2120954896363200630"


def _page(n: int) -> dict:
    return json.loads((SAMPLES / f"timeline-page-{n}.json").read_text(encoding="utf-8"))


class FakeClient:
    """Serves queued pages (or exceptions) and records each call."""

    def __init__(self, pages: list) -> None:
        self._pages = list(pages)
        self.calls: list[tuple[str, str | None, bool]] = []

    def get_profile_statuses(self, handle, cursor, with_replies):
        self.calls.append((handle, cursor, with_replies))
        page = self._pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


class EndlessClient:
    """Every page holds 20 fresh ids and always has a next cursor."""

    def __init__(self, template: dict) -> None:
        self._template = template
        self.pages = 0

    def get_profile_statuses(self, handle, cursor, with_replies):
        self.pages += 1
        base = self.pages * 1000
        results = []
        for i in range(20):
            item = json.loads(json.dumps(self._template))
            item["id"] = str(base + i)
            results.append(item)
        return {"code": 200, "results": results, "cursor": {"bottom": f"C{self.pages}"}}


def _fetcher(client, sleeps: list[float]) -> TimelineFetcher:
    return TimelineFetcher(client, sleeper=sleeps.append, rng=random.Random(7))


def test_fixture_item_maps_like_map_v2_status_apart_from_reposted_by() -> None:
    item = next(i for i in _page(1)["results"] if not i.get("reposted_by"))
    mapped = map_timeline_item(item)
    expected = dataclasses.replace(map_v2_status(item), reposted_by=None)
    assert mapped == expected
    assert mapped.reposted_by is None


def test_fixture_repost_records_reposted_by_and_keeps_photos() -> None:
    item = next(i for i in _page(1)["results"] if i["id"] == REPOST_WITH_PHOTOS_ID)
    mapped = map_timeline_item(item)
    assert mapped.reposted_by == item["reposted_by"]["screen_name"]
    assert mapped.author.screen_name == item["author"]["screen_name"]
    assert mapped.author.screen_name != mapped.reposted_by
    assert len(mapped.media.photos) == len(item["media"]["photos"]) == 20


def test_fetcher_pages_through_fixtures_with_delay() -> None:
    page1, page2 = _page(1), _page(2)
    page2 = {**page2, "cursor": {}}
    client = FakeClient([page1, page2])
    sleeps: list[float] = []
    tweets = list(_fetcher(client, sleeps).iterate("dinkin_flickaa", None))
    assert len(tweets) == len(page1["results"]) + len(page2["results"])
    assert client.calls[1][1] == page1["cursor"]["bottom"]
    assert len(sleeps) == 1 and 1.0 <= sleeps[0] <= 3.0


def test_limit_none_yields_exactly_default_from_endless_source() -> None:
    template = _page(1)["results"][1]
    client = EndlessClient(template)
    sleeps: list[float] = []
    tweets = list(_fetcher(client, sleeps).iterate("dinkin_flickaa", None))
    assert DEFAULT_TIMELINE_LIMIT == 100
    assert len(tweets) == 100
    assert len({t.id for t in tweets}) == 100
    assert client.pages == 5


def test_page_three_failure_keeps_earlier_tweets_and_records_failure() -> None:
    page1, page2 = _page(1), _page(2)
    client = FakeClient([page1, page2, ApiFailureError("boom")])
    fetcher = _fetcher(client, [])
    tweets = list(fetcher.iterate("dinkin_flickaa", 1000))
    assert len(tweets) == len(page1["results"]) + len(page2["results"])
    assert len(fetcher.failures) == 1
    marker, reason = fetcher.failures[0]
    assert marker == "page[2]"
    assert "boom" in reason


def test_first_page_failure_propagates() -> None:
    fetcher = _fetcher(FakeClient([ApiFailureError("boom")]), [])
    with pytest.raises(ApiFailureError):
        list(fetcher.iterate("dinkin_flickaa", None))
