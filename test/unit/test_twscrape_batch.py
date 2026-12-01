"""Batch continue-on-error for the real twscrape backend (R10.2, R10.3).

A bad item used to abort the whole timeline: the backend collected everything
before yielding, so one mapping error produced zero tweets and a failure
mislabelled ``item[0]``. The tests use a twscrape-shaped fake api and the real
backend, so they exercise the actual structure rather than a hand-written
generator.
"""

import datetime
import json
from types import SimpleNamespace

from x_archiver.archiver import Archiver, Writers
from x_archiver.backends.backoff import BackoffPolicy
from x_archiver.backends.twscrape_backend import TwscrapeBackend
from x_archiver.target_resolver import UserTarget

UTC = datetime.UTC


def _tweet(tweet_id: int, *, bad: bool = False) -> SimpleNamespace:
    date = "not-a-date" if bad else datetime.datetime(2023, 1, 1, tzinfo=UTC)
    return SimpleNamespace(
        id_str=str(tweet_id),
        id=tweet_id,
        url=f"https://x.com/u/status/{tweet_id}",
        rawContent="text",
        date=date,
        user=SimpleNamespace(username="u", displayname="U", id_str="1", id=1),
        media=None,
    )


class _Api:
    def __init__(self, items: list) -> None:
        self._items = items

    async def user_by_login(self, name: str) -> SimpleNamespace:
        return SimpleNamespace(id=1)

    async def user_tweets(self, uid: int, limit: int = -1):
        for item in self._items:
            yield item


def _archive(tmp_path, items: list):
    cookies = tmp_path / "cookies.json"
    cookies.write_text(json.dumps({"auth_token": "a", "ct0": "b"}), encoding="utf-8")
    backoff = BackoffPolicy(min_delay_s=0, max_delay_s=0, sleeper=lambda seconds: None)
    backend = TwscrapeBackend(str(cookies), backoff, api=_Api(items))
    out = tmp_path / "out"
    summary = Archiver(backend, str(out), Writers.default()).archive_user_timeline(
        UserTarget("u"), None
    )
    metadata = json.loads((out / "u" / "metadata.json").read_text(encoding="utf-8"))
    return summary, [t["id"] for t in metadata["tweets"]]


def test_bad_item_does_not_drop_the_good_ones(tmp_path) -> None:
    _, written = _archive(tmp_path, [_tweet(1), _tweet(2, bad=True), _tweet(3)])
    assert written == ["1", "3"]


def test_failure_is_recorded_against_the_right_item(tmp_path) -> None:
    summary, _ = _archive(tmp_path, [_tweet(1), _tweet(2, bad=True), _tweet(3)])
    assert [failure.item_id for failure in summary.failures] == ["2"]


def test_clean_timeline_records_no_failures(tmp_path) -> None:
    summary, written = _archive(tmp_path, [_tweet(1), _tweet(2)])
    assert written == ["1", "2"]
    assert not summary.has_failures()
