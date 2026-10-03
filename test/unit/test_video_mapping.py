"""Unit tests for video mapping + URL-list recording against the real fixture.

These tests load the live-captured video tweet fixture
(``test/spike-samples/video-tweet.json``, captured in Task 13.1) and verify two
things end to end, with NO network access:

1. ``map_api_tweet`` populates a ``Video`` from the real ``media.videos`` object:
   the single direct mp4 ``url``, ``type == "video"``, ``format == "video/mp4"``,
   and ``thumbnail_url`` / ``width`` / ``height`` / ``duration`` (R7.2, R7.3).
   The live object ALSO carries multi-bitrate ``formats`` / ``variants`` and a
   ``publisher`` key that the model does not map; the mapper must tolerate and
   ignore those extra keys without error.

2. ``VideoUrlListWriter`` records the ``Video.url`` (the single direct mp4 link)
   plus the tweet URL to the URL-list artifact WITHOUT downloading anything: no
   HTTP client is constructed or invoked (R7.2).

Validates: Requirements R7.2, R7.3
"""

import json
import socket
from pathlib import Path

import pytest

from x_archiver.backends.fxembed_backend import map_api_tweet
from x_archiver.models import Video
from x_archiver.output.video_url_list_writer import (
    VIDEO_URL_LIST_FILENAME,
    VideoUrlListWriter,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "spike-samples"

# The single direct mp4 link expected from the real fixture's media.videos[0].url.
EXPECTED_MP4_URL = (
    "https://video.twimg.com/ext_tw_video/1841204388993646595/pu/vid/"
    "avc1/1280x720/NRpzIavCR5W-jWFh.mp4?tag=12"
)
EXPECTED_TWEET_URL = "https://x.com/DivineDropbear/status/1841206275088290279"


def _load_video_tweet() -> dict:
    """Load the real video fixture envelope and return its raw ``tweet`` dict."""
    payload = json.loads(
        (FIXTURES_DIR / "video-tweet.json").read_text(encoding="utf-8")
    )
    assert payload["code"] == 200
    return payload["tweet"]


# --- map_api_tweet: Video population (R7.2, R7.3) ---------------------------


def test_map_api_tweet_populates_single_video() -> None:
    """The real fixture yields exactly one mapped Video (R7.2)."""
    tweet = map_api_tweet(_load_video_tweet())

    assert tweet.media is not None
    assert len(tweet.media.videos) == 1
    assert tweet.media.photos == []


def test_mapped_video_has_single_direct_mp4_url() -> None:
    """Video.url is the single direct mp4 link, stored verbatim (R7.2, R7.3)."""
    video = map_api_tweet(_load_video_tweet()).media.videos[0]

    assert isinstance(video, Video)
    assert video.url == EXPECTED_MP4_URL
    assert video.url.endswith(".mp4?tag=12")


def test_mapped_video_type_and_format() -> None:
    """type is 'video' and format is 'video/mp4' from the live schema (R7.2)."""
    video = map_api_tweet(_load_video_tweet()).media.videos[0]

    assert video.type == "video"
    assert video.format == "video/mp4"


def test_mapped_video_thumbnail_dimensions_and_duration() -> None:
    """thumbnail_url / width / height / duration are populated (R7.2)."""
    video = map_api_tweet(_load_video_tweet()).media.videos[0]

    assert video.thumbnail_url == (
        "https://pbs.twimg.com/ext_tw_video_thumb/1841204388993646595/pu/"
        "img/KKN8tSQm60z2FmtE.jpg"
    )
    assert video.width == 1920
    assert video.height == 1080
    assert video.duration == pytest.approx(29.626)


def test_mapper_tolerates_extra_multibitrate_keys() -> None:
    """formats / variants / publisher are present in the raw but ignored.

    Task 13.1 confirmed the live object carries a multi-bitrate ``formats``
    array, a ``variants`` array and a ``publisher`` key. The MVP models only the
    single top-level ``url``; mapping must not raise on those extra keys, and the
    mapped Video must expose no attribute derived from them (R7.2, R7.3).
    """
    raw_tweet = _load_video_tweet()

    # Guard: the fixture really does carry the extra keys we claim to tolerate.
    raw_video = raw_tweet["media"]["videos"][0]
    assert "formats" in raw_video
    assert "variants" in raw_video
    assert "publisher" in raw_video

    # Mapping must succeed and record only the single direct url.
    video = map_api_tweet(raw_tweet).media.videos[0]
    assert video.url == EXPECTED_MP4_URL
    assert not hasattr(video, "formats")
    assert not hasattr(video, "variants")
    assert not hasattr(video, "publisher")


# --- VideoUrlListWriter: record without downloading (R7.2) ------------------


def test_writer_records_mp4_and_tweet_url_no_download(tmp_path, monkeypatch) -> None:
    """The writer records the mp4 url + tweet url and makes no network call.

    Any socket connection attempt is trapped and fails the test, proving the
    writer records the URL rather than downloading the video (R7.2).
    """

    def _fail_on_connect(*_args, **_kwargs):
        raise AssertionError("VideoUrlListWriter must not open a network socket")

    # Fail fast if the writer (or anything it calls) tries to reach the network.
    monkeypatch.setattr(socket.socket, "connect", _fail_on_connect)

    tweet = map_api_tweet(_load_video_tweet())
    videos = tweet.media.videos

    path = VideoUrlListWriter().write(str(tmp_path), videos, [tweet.url])

    assert Path(path).name == VIDEO_URL_LIST_FILENAME
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    assert lines == [EXPECTED_MP4_URL, EXPECTED_TWEET_URL]
