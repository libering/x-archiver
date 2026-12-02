"""Entering a thread at any tweet must archive the whole thread once.

Found against the live API: for a tweet in the middle of a thread, ``thread[0]``
is the FIRST tweet of the thread, not the requested one. The old mapper assumed
``thread[0] == status`` and dropped it, which duplicated the requested tweet and
lost the true opening tweet. These tests reuse the real 31-tweet capture.
"""

import copy
import json
from pathlib import Path

import pytest

from x_archiver.backends.fxembed_thread import map_thread

FIXTURE = Path(__file__).resolve().parents[1] / "spike-samples" / "thread-multi.json"


def _envelope(entry_index: int) -> dict:
    """The real capture, re-entered at ``thread[entry_index]`` as the focal tweet."""
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    raw["status"] = copy.deepcopy(raw["thread"][entry_index])
    return raw


def _ids(thread) -> list[str]:
    return [thread.root.id] + [t.id for t in thread.tweets]


@pytest.mark.parametrize("entry_index", [0, 1, 4, 15, 30])
def test_every_tweet_is_archived_exactly_once(entry_index: int) -> None:
    raw = _envelope(entry_index)
    expected = {t["id"] for t in raw["thread"]}
    ids = _ids(map_thread(raw))
    assert len(ids) == len(set(ids)), "no tweet may appear twice"
    assert set(ids) == expected, "no tweet may be lost"


@pytest.mark.parametrize("entry_index", [0, 4, 30])
def test_root_is_the_requested_tweet(entry_index: int) -> None:
    raw = _envelope(entry_index)
    assert map_thread(raw).root.id == raw["thread"][entry_index]["id"]


@pytest.mark.parametrize("entry_index", [0, 4, 30])
def test_other_tweets_are_oldest_first(entry_index: int) -> None:
    others = [int(t.id) for t in map_thread(_envelope(entry_index)).tweets]
    assert others == sorted(others)


@pytest.mark.parametrize("entry_index", [0, 4, 30])
def test_written_thread_is_chronological(entry_index: int) -> None:
    from x_archiver.archiver import _thread_tweets

    ids = [int(t.id) for t in _thread_tweets(map_thread(_envelope(entry_index)))]
    assert ids == sorted(ids)
