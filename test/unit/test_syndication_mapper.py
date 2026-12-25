"""Example tests for ``map_syndication_tweet`` against live-captured fixtures.

No network: ``syndication-photos.json`` (20 photos) and
``syndication-video.json`` (one video with three mp4 bitrates plus an HLS
playlist) come from ``test/spike-samples``.
"""

import json
from pathlib import Path

import pytest

from x_archiver.backends.syndication_mapper import map_syndication_tweet

_SAMPLES = Path(__file__).resolve().parents[1] / "spike-samples"


def _load(name: str) -> dict:
    return json.loads((_SAMPLES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def photos_raw() -> dict:
    return _load("syndication-photos.json")


@pytest.fixture(scope="module")
def video_raw() -> dict:
    return _load("syndication-video.json")


def test_photos_fetch_source_and_identity(photos_raw: dict) -> None:
    tweet = map_syndication_tweet(photos_raw)
    assert tweet.fetch_source == "syndication"
    assert tweet.id == "2120954896363200630"
    assert tweet.url == "https://x.com/justinbieber/status/2120954896363200630"
    assert tweet.author.screen_name == "justinbieber"
    assert tweet.likes == photos_raw["favorite_count"]


def test_photos_all_20_mapped_in_order_with_orig_suffix(photos_raw: dict) -> None:
    tweet = map_syndication_tweet(photos_raw)
    assert tweet.media is not None
    photos = tweet.media.photos
    assert len(photos) == 20
    assert tweet.media.videos == []
    assert all(p.url.endswith("?name=orig") for p in photos)
    expected = [m["media_url_https"] + "?name=orig" for m in photos_raw["mediaDetails"]]
    assert [p.url for p in photos] == expected
    assert photos[0].width == 2048
    assert photos[0].height == 1356


def test_photos_created_at_uses_fxembed_format(photos_raw: dict) -> None:
    tweet = map_syndication_tweet(photos_raw)
    assert tweet.created_at == "Thu Nov 12 19:00:27 +0000 2026"
    assert tweet.created_timestamp == 1794510027


def test_video_picks_highest_bitrate_mp4(video_raw: dict) -> None:
    tweet = map_syndication_tweet(video_raw)
    assert tweet.fetch_source == "syndication"
    assert tweet.media is not None
    assert tweet.media.photos == []
    assert len(tweet.media.videos) == 1
    video = tweet.media.videos[0]
    assert video.type == "video"
    assert video.format == "video/mp4"
    assert video.url.endswith("1280x720/NRpzIavCR5W-jWFh.mp4?tag=12")
    assert "video.twimg.com" in video.url
    assert ".m3u8" not in video.url
    assert (video.width, video.height) == (1920, 1080)
    assert video.duration == pytest.approx(29.626)
    assert video.thumbnail_url.endswith("KKN8tSQm60z2FmtE.jpg")


def test_video_without_mp4_variant_is_skipped(video_raw: dict) -> None:
    raw = json.loads(json.dumps(video_raw))
    variants = raw["mediaDetails"][0]["video_info"]["variants"]
    raw["mediaDetails"][0]["video_info"]["variants"] = [
        v for v in variants if v["content_type"] != "video/mp4"
    ]
    assert map_syndication_tweet(raw).media is None


def test_animated_gif_maps_to_gif_type(video_raw: dict) -> None:
    raw = json.loads(json.dumps(video_raw))
    raw["mediaDetails"][0]["type"] = "animated_gif"
    video = map_syndication_tweet(raw).media.videos[0]
    assert video.type == "gif"
