"""Unit tests for ``map_thread`` against the captured self-thread fixture (Task 8.3).

These tests parse the real, live-captured FxEmbed **v2** thread envelope in
``test/spike-samples/thread-multi.json`` — a 31-tweet Naval self-thread from the
``GET /2/thread/:id`` endpoint whose envelope is ``{ status, thread, author, code }``
— and assert that ``map_thread`` assembles the ``Thread`` model correctly (R3.1,
R3.2):

- ``root`` is the subject tweet (``root.id == status.id``).
- The self-thread tweets are assembled in chronological order (strictly
  ascending ids).
- The mapping choice ``Thread.tweets = thread[1:]`` holds (``thread[0]``
  duplicates the root), so a 31-element ``thread`` array yields 30 self-thread
  tweets.
- The first self-thread tweet's ``replying_to`` points back to the root id, and
  the root's ``replying_to`` is ``None``.
- v2 field renames are mapped (``reposts`` -> ``retweets``; ``embed_card`` ->
  ``twitter_card``).
- Media-less v2 tweets (empty ``{}`` media object) map ``media`` to ``None``.

The fixture is loaded from disk rather than inlined so the tests validate the
mapper against the actual observed schema shape, not an assumed one.

Validates: Requirements R3.1, R3.2
"""

import json
from pathlib import Path

from x_archiver.backends.fxembed_thread import map_thread
from x_archiver.models import Thread, Tweet

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "spike-samples"
FIXTURE_NAME = "thread-multi.json"


def _load_thread_envelope() -> dict:
    """Load the v2 ``{ status, thread, author, code }`` envelope from disk."""
    payload = json.loads((FIXTURES_DIR / FIXTURE_NAME).read_text(encoding="utf-8"))
    assert payload["code"] == 200
    return payload


def _load_raw() -> dict:
    """Return the raw fixture dict without the code assertion, for cross-checks."""
    return json.loads((FIXTURES_DIR / FIXTURE_NAME).read_text(encoding="utf-8"))


# --- Root / subject tweet ---------------------------------------------------


def test_map_thread_root_is_subject_tweet() -> None:
    """``root`` is the subject tweet: root.id equals the envelope status.id (R3.1)."""
    raw = _load_thread_envelope()
    thread = map_thread(raw)

    assert isinstance(thread, Thread)
    assert isinstance(thread.root, Tweet)
    assert thread.root.id == raw["status"]["id"]


def test_map_thread_root_replying_to_is_none() -> None:
    """The root of a self-thread replies to nothing (R3.2)."""
    thread = map_thread(_load_thread_envelope())

    assert thread.root.replying_to is None


# --- Self-thread assembly ---------------------------------------------------


def test_map_thread_drops_duplicated_root_from_tweets() -> None:
    """``tweets`` is ``thread[1:]``: 31 elements -> 30 self-thread tweets (R3.2)."""
    raw = _load_thread_envelope()
    thread = map_thread(raw)

    # The fixture is a known 31-tweet self-thread; thread[0] duplicates the root.
    assert len(raw["thread"]) == 31
    assert len(thread.tweets) == 30

    # thread[0] duplicates the root, so it must NOT reappear as the first tweet.
    assert thread.tweets[0].id != thread.root.id
    assert thread.tweets[0].id == raw["thread"][1]["id"]


def test_map_thread_tweets_in_chronological_order() -> None:
    """Self-thread tweets are assembled in order: strictly ascending ids (R3.2)."""
    thread = map_thread(_load_thread_envelope())

    ids = [int(tweet.id) for tweet in thread.tweets]
    assert ids == sorted(ids)
    # Offset pairing (a list with its own tail) intentionally has mismatched
    # lengths, so strict=False is correct here rather than an error.
    assert all(earlier < later for earlier, later in zip(ids, ids[1:], strict=False))

    # The whole self-thread (root first, then tweets) is likewise ascending.
    full = [int(thread.root.id)] + ids
    assert all(earlier < later for earlier, later in zip(full, full[1:], strict=False))


def test_map_thread_first_tweet_replies_to_root() -> None:
    """The first self-thread tweet's replying_to points back to the root id (R3.2)."""
    thread = map_thread(_load_thread_envelope())

    assert thread.tweets[0].replying_to == thread.root.id


def test_map_thread_shares_one_author() -> None:
    """Every tweet in the self-thread shares the single author (R3.2)."""
    raw = _load_thread_envelope()
    thread = map_thread(raw)

    expected_author = raw["author"]["screen_name"]
    assert thread.root.author.screen_name == expected_author
    assert all(tweet.author.screen_name == expected_author for tweet in thread.tweets)


# --- v2 field renames -------------------------------------------------------


def test_map_thread_maps_v2_field_renames_on_root() -> None:
    """v2 renames map through: reposts -> retweets, embed_card -> twitter_card (R3.2)."""
    raw = _load_thread_envelope()
    thread = map_thread(raw)

    # reposts (v2) is surfaced on the model's `retweets` field.
    assert raw["status"]["reposts"] == 78893
    assert thread.root.retweets == 78893

    # embed_card (v2) is surfaced on the model's `twitter_card` field.
    assert thread.root.twitter_card == raw["status"]["embed_card"]


def test_map_thread_maps_v2_field_renames_on_self_thread_tweet() -> None:
    """The rename also applies to the self-thread tweets, not only the root (R3.2)."""
    raw = _load_thread_envelope()
    thread = map_thread(raw)

    first_raw = raw["thread"][1]
    assert thread.tweets[0].retweets == first_raw.get("reposts", 0)
    assert thread.tweets[0].twitter_card == first_raw.get("embed_card")


# --- Media-less v2 tweets ---------------------------------------------------


def test_map_thread_media_less_tweets_map_media_to_none() -> None:
    """Media-less v2 tweets (empty {} media object) map media to None (R7.1, R8.3)."""
    raw = _load_raw()
    thread = map_thread(raw)

    # The fixture's tweets all carry an empty {} media object (no attachments).
    assert raw["status"].get("media") == {}
    assert thread.root.media is None
    assert all(tweet.media is None for tweet in thread.tweets)
