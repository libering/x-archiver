"""Unit tests for ``map_api_tweet`` against saved spike fixtures (Task 7).

These tests parse the real, live-captured FxEmbed fixtures in
``test/spike-samples/`` and assert the mapper extracts the envelope's raw
``APITweet`` dict onto the ``Tweet`` model correctly: counts, author, and
``raw_text`` (R8.1, R8.2), and that a photo's ``url`` is stored verbatim with
``?name=orig`` intact and never re-appended with ``:orig`` (R7.1).

Fixtures are loaded from disk rather than inlined so the tests validate the
mapper against the actual observed schema shape, not an assumed one.

Validates: Requirements R8.1, R8.2, R7.1
"""

import json
from pathlib import Path

import pytest

from x_archiver.backends.fxembed_backend import map_api_tweet
from x_archiver.models import Tweet, User

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "spike-samples"


def _load_tweet(fixture_name: str) -> dict:
    """Load a fixture envelope and return its raw ``tweet`` dict (R8.1)."""
    payload = json.loads((FIXTURES_DIR / fixture_name).read_text(encoding="utf-8"))
    assert payload["code"] == 200
    return payload["tweet"]


# --- Text-only tweet fixture -----------------------------------------------


def test_map_text_tweet_core_fields_and_counts() -> None:
    """A text-only tweet maps its id/text/counts and nullable views (R8.2)."""
    tweet = map_api_tweet(_load_tweet("text-tweet.json"))

    assert isinstance(tweet, Tweet)
    assert tweet.id == "20"
    assert tweet.url == "https://x.com/jack/status/20"
    assert tweet.text == "just setting up my twttr"
    assert tweet.created_timestamp == 1142974214
    assert tweet.lang == "en"

    # Counts extracted verbatim from the fixture (R8.2).
    assert tweet.likes == 309042
    assert tweet.retweets == 124663
    assert tweet.replies == 18063
    assert tweet.bookmarks == 21806
    assert tweet.quotes == 7246
    assert tweet.views is None  # nullable in the live schema

    # No media object on a text-only tweet.
    assert tweet.media is None


def test_map_text_tweet_author_and_raw_text() -> None:
    """The author maps to a User and raw_text is retained as-is (R8.2)."""
    tweet = map_api_tweet(_load_tweet("text-tweet.json"))

    assert isinstance(tweet.author, User)
    assert tweet.author.screen_name == "jack"
    assert tweet.author.name == "jack"
    assert tweet.author.id == "12"
    assert tweet.author.followers == 12388805
    assert tweet.author.verified is True  # from nested verification object

    # raw_text kept as the { text, display_text_range, facets[] } structure.
    assert tweet.raw_text is not None
    assert tweet.raw_text["text"] == "just setting up my twttr"
    assert tweet.raw_text["display_text_range"] == [0, 24]
    assert tweet.raw_text["facets"] == []


# --- Photo tweet fixture ---------------------------------------------------


def test_map_photo_tweet_author_and_counts() -> None:
    """The photo tweet maps its author and large counts correctly (R8.2)."""
    tweet = map_api_tweet(_load_tweet("photo-tweet.json"))

    assert tweet.id == "896523232098078720"
    assert tweet.author.screen_name == "BarackObama"
    assert tweet.author.name == "Barack Obama"
    assert tweet.author.followers == 118988995
    assert tweet.author.verified is True

    assert tweet.likes == 3405324
    assert tweet.retweets == 1218207
    assert tweet.replies == 58232
    assert tweet.bookmarks == 2535
    assert tweet.quotes == 58242
    assert tweet.twitter_card == "summary_large_image"
    assert tweet.possibly_sensitive is False
    assert tweet.is_note_tweet is False


def test_map_photo_url_retains_name_orig_verbatim() -> None:
    """Photo.url must retain ?name=orig verbatim, never re-appending :orig (R7.1)."""
    tweet = map_api_tweet(_load_tweet("photo-tweet.json"))

    assert tweet.media is not None
    assert len(tweet.media.photos) == 1
    photo = tweet.media.photos[0]

    expected = "https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig"
    assert photo.url == expected
    # Stored verbatim: exactly one ?name=orig and no :orig re-append (R7.1).
    assert photo.url.count("name=orig") == 1
    assert ":orig" not in photo.url
    assert photo.type == "photo"
    assert photo.width == 1200
    assert photo.height == 800


def test_map_photo_tweet_has_no_videos() -> None:
    """A photo-only tweet yields an empty videos list (R8.3)."""
    tweet = map_api_tweet(_load_tweet("photo-tweet.json"))

    assert tweet.media is not None
    assert tweet.media.videos == []
    # The raw 'all' collection is retained as a placeholder without processing.
    assert tweet.media.all_raw is not None


# --- Defensive edge case ---------------------------------------------------


def test_map_tweet_without_optional_fields_uses_defaults() -> None:
    """Missing optional fields fall back to model defaults, not errors (R8.2)."""
    minimal = {
        "id": "1",
        "url": "https://x.com/x/status/1",
        "text": "hi",
        "created_at": "Tue Mar 21 20:50:14 +0000 2006",
        "created_timestamp": 1142974214,
        "author": {"screen_name": "x", "name": "X"},
    }

    tweet = map_api_tweet(minimal)

    assert tweet.likes == 0
    assert tweet.retweets == 0
    assert tweet.views is None
    assert tweet.media is None
    assert tweet.is_note_tweet is False
    assert tweet.author.verified is False


def test_map_tweet_missing_required_field_raises() -> None:
    """A missing required field fails fast rather than masking the bad input."""
    with pytest.raises(KeyError):
        map_api_tweet({"url": "https://x.com/x/status/1"})
