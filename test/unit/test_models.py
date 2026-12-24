"""Unit tests for the interface-first data models (Task 2).

These tests construct each dataclass, assert it serializes to a JSON-ready dict
via ``to_json_dict``, and confirm the JSON is round-trippable through the stdlib
``json`` module without a custom encoder. They also lock in the schema decision
that ``Photo.url`` is stored verbatim (already ``?name=orig``, never re-appended).

Validates: Requirements R7.1, R7.3, R8.2, R8.3
"""

import json

from x_archiver.models import (
    Media,
    Photo,
    Thread,
    Tweet,
    User,
    Video,
    to_json_dict,
)

ORIG_PHOTO_URL = "https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig"
DIRECT_MP4_URL = "https://video.twimg.com/amplify_video/123/vid/720x1280/abc.mp4"


def _make_user() -> User:
    return User(
        screen_name="BarackObama",
        name="Barack Obama",
        id="813286",
        followers=118988995,
        following=500012,
        tweets=16000,
        media_count=2849,
        description="Dad, husband, President, citizen.",
        location="Washington, DC",
        joined="Mon Mar 05 22:08:25 +0000 2007",
        protected=False,
        verified=True,
        avatar_url="https://pbs.twimg.com/profile_images/1/x_200x200.jpg",
        banner_url="https://pbs.twimg.com/profile_banners/813286/1712782825",
    )


def _make_tweet(author: User, media: Media | None = None) -> Tweet:
    return Tweet(
        id="896523232098078720",
        url="https://x.com/BarackObama/status/896523232098078720",
        text='"No one is born hating another person..."',
        created_at="Sun Aug 13 00:06:09 +0000 2017",
        created_timestamp=1502582769,
        author=author,
        raw_text={"text": "...", "display_text_range": [0, 108], "facets": []},
        lang="en",
        source="Twitter for iPhone",
        is_note_tweet=False,
        community_note=None,
        likes=3405324,
        retweets=1218207,
        replies=58232,
        views=None,
        bookmarks=2535,
        quotes=58242,
        possibly_sensitive=False,
        twitter_card="summary_large_image",
        media=media,
    )


def test_photo_url_stored_verbatim_no_orig_reappend() -> None:
    """Photo.url must be kept exactly as supplied (already ?name=orig) (R7.1)."""
    photo = Photo(type="photo", url=ORIG_PHOTO_URL, width=1200, height=800)

    assert photo.url == ORIG_PHOTO_URL
    # No accidental double suffixing of :orig or ?name=orig.
    assert photo.url.count("name=orig") == 1
    assert ":orig" not in photo.url


def test_video_is_single_direct_mp4_no_formats_array() -> None:
    """Video is modeled as a single direct link, not a multi-bitrate array (R7.3)."""
    video = Video(
        type="video",
        url=DIRECT_MP4_URL,
        thumbnail_url="https://pbs.twimg.com/thumb.jpg",
        width=720,
        height=1280,
        format="video/mp4",
        duration=12.5,
    )
    data = to_json_dict(video)

    assert data["url"] == DIRECT_MP4_URL
    assert "formats" not in data
    assert data["type"] == "video"


def test_media_placeholders_default_to_none() -> None:
    """all/external/mosaic are retained as raw placeholders, defaulting empty (R8.3)."""
    media = Media()

    assert media.photos == []
    assert media.videos == []
    assert media.all_raw is None
    assert media.external_raw is None
    assert media.mosaic_raw is None


def test_user_serializes_to_json_ready_dict() -> None:
    user = _make_user()
    data = to_json_dict(user)

    assert data["screen_name"] == "BarackObama"
    assert data["verified"] is True
    # JSON-ready: encodes without a custom encoder.
    assert json.loads(json.dumps(data)) == data


def test_tweet_serializes_with_nested_author_and_media() -> None:
    """A full Tweet serializes recursively, including counts and placeholders (R8.2, R8.3)."""
    photo = Photo(type="photo", url=ORIG_PHOTO_URL, width=1200, height=800)
    media = Media(photos=[photo])
    tweet = _make_tweet(_make_user(), media=media)

    data = to_json_dict(tweet)

    # Nested dataclasses are recursively converted to plain dicts.
    assert data["author"]["screen_name"] == "BarackObama"
    assert data["media"]["photos"][0]["url"] == ORIG_PHOTO_URL
    # Counts and observed flags are present (R8.2).
    assert data["likes"] == 3405324
    assert data["is_note_tweet"] is False
    assert data["community_note"] is None
    # Raw placeholders present and empty (R8.3).
    assert data["quote_raw"] is None
    assert data["poll_raw"] is None
    # Whole structure is JSON round-trippable.
    assert json.loads(json.dumps(data)) == data


def test_thread_root_and_self_thread_serialization() -> None:
    """Thread.root is the subject tweet; extra self-thread tweets serialize in order."""
    author = _make_user()
    root = _make_tweet(author)
    follow_up = _make_tweet(author)
    thread = Thread(root=root, tweets=[follow_up])

    data = to_json_dict(thread)

    assert data["root"]["id"] == root.id
    assert len(data["tweets"]) == 1
    assert data["tweets"][0]["id"] == follow_up.id
    assert json.loads(json.dumps(data)) == data


def test_thread_defaults_to_empty_self_thread() -> None:
    thread = Thread(root=_make_tweet(_make_user()))

    assert thread.tweets == []


def test_tweet_json_emits_fetch_source_and_reposted_by() -> None:
    """Both provenance keys are always emitted, with their defaults (R4.1, R9.1, R9.3)."""
    data = to_json_dict(_make_tweet(_make_user()))

    assert data["fetch_source"] == "fxembed"
    assert data["reposted_by"] is None

    reposted = _make_tweet(_make_user())
    reposted.fetch_source = "syndication"
    reposted.reposted_by = "someone"
    data = to_json_dict(reposted)

    assert data["fetch_source"] == "syndication"
    assert data["reposted_by"] == "someone"
