"""Tombstones inside a thread or as a quote are recorded, not crashed on.

Found with synthetic data in the live tombstone shape (id, url, reason, message,
but no text/author): a tombstone inside a thread raised KeyError('text'), which
the CLI does not catch, so the whole archive failed with a traceback. A quoted
tombstone did not crash but was only buried in ``quote_raw``.
"""

import json

from x_archiver.archiver import Archiver, Writers
from x_archiver.backends.fxembed_backend import FxEmbedBackend
from x_archiver.backends.fxembed_thread import map_thread, map_v2_status
from x_archiver.models import to_json_dict
from x_archiver.target_resolver import TweetTarget


def _status(i: int, **extra) -> dict:
    base = {
        "id": str(i), "url": f"https://x.com/u/status/{i}", "text": "t", "created_at": "x",
        "created_timestamp": 1, "author": {"screen_name": "u", "name": "U"}, "media": {},
    }
    base.update(extra)
    return base


def _tomb(i: int, reason: str | None = "deleted") -> dict:
    tomb = {"type": "tombstone", "provider": "twitter", "message": "This post was deleted",
            "id": str(i), "url": f"https://x.com/i/status/{i}"}
    if reason is not None:
        tomb["reason"] = reason
    return tomb


def _envelope() -> dict:
    return {"status": _status(3), "thread": [_status(1), _tomb(2), _status(3)], "code": 200}


def test_tombstone_inside_a_thread_does_not_crash() -> None:
    thread = map_thread(_envelope())
    assert thread.root.id == "3"
    assert [t.id for t in thread.tweets] == ["1"]


def test_tombstone_inside_a_thread_is_recorded() -> None:
    [gone] = map_thread(_envelope()).unavailable
    assert (gone.id, gone.reason, gone.url) == ("2", "deleted", "https://x.com/i/status/2")
    assert gone.message == "This post was deleted"


def test_missing_reason_is_reported_as_unknown() -> None:
    raw = {"status": _status(3), "thread": [_tomb(2, reason=None), _status(3)], "code": 200}
    assert map_thread(raw).unavailable[0].reason == "unknown"


def test_thread_without_tombstones_has_no_unavailable_entries() -> None:
    raw = {"status": _status(2), "thread": [_status(1), _status(2)], "code": 200}
    assert map_thread(raw).unavailable == []


def test_quoted_tombstone_is_recorded_on_the_tweet() -> None:
    tweet = map_v2_status(_status(5, quote=_tomb(4, "suspended")))
    assert tweet.quote_unavailable is not None
    assert (tweet.quote_unavailable.id, tweet.quote_unavailable.reason) == ("4", "suspended")
    assert tweet.quote_media is None
    assert json.loads(json.dumps(to_json_dict(tweet)))["quote_unavailable"]["reason"] == "suspended"


def test_a_normal_quote_is_not_marked_unavailable() -> None:
    assert map_v2_status(_status(5, quote=_status(4))).quote_unavailable is None


class _Client:
    def get_thread_v2(self, tweet_id: str) -> dict:
        return _envelope()


class _NoImages:
    def download(self, subdir, photos):
        return []


def test_archive_writes_the_thread_and_lists_what_was_unavailable(tmp_path) -> None:
    writers = Writers.default()
    writers.image_downloader = _NoImages()
    Archiver(FxEmbedBackend(client=_Client()), str(tmp_path), writers).archive_tweet(
        TweetTarget("3")
    )
    doc = json.loads((tmp_path / "3" / "metadata.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in doc["tweets"]] == ["1", "3"]
    assert doc["unavailable"] == [
        {"id": "2", "url": "https://x.com/i/status/2", "reason": "deleted",
         "message": "This post was deleted"}
    ]
