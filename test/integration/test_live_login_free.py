"""Live login-free tests, SKIPPED BY DEFAULT (Task 14).

These tests hit the real FxEmbed and syndication endpoints, so they only run
when ``RUN_LIVE_IT=1`` is exported. Ordinary ``pytest`` and CI runs never touch
the network. Gating mirrors ``test_enhanced_mode.py`` (a module-level
``skipif``), so no extra pytest marker needs registering.

Validates: Requirements 11.3
"""

import json
import os
from pathlib import Path

import httpx
import pytest

from x_archiver.backends.fxembed_client import USER_AGENT, FxEmbedClient
from x_archiver.backends.syndication_client import SyndicationClient
from x_archiver.cli import EXIT_OK, main
from x_archiver.output.archivebot_url_list_writer import ARCHIVEBOT_URL_LIST_FILENAME
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.json_writer import METADATA_FILENAME

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_IT") != "1",
    reason="live network test: set RUN_LIVE_IT=1 to run against real X endpoints",
)

LIVE_HANDLE = "dinkin_flickaa"
TIMELINE_LIMIT = 45
PHOTO_TWEET_ID = "2120954896363200630"
EXPECTED_PHOTO_COUNT = 20
VIDEO_FIXTURE = Path(__file__).resolve().parents[1] / "spike-samples" / "syndication-video.json"


def test_live_timeline_limit_45_pages_and_keeps_raw_photo_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """--limit 45 yields 45 unique Tweets over several pages, all photo URLs listed."""
    cursors: list[str | None] = []
    original = FxEmbedClient.get_profile_statuses

    def counting(self, handle, cursor=None, *args, **kwargs):
        cursors.append(cursor)
        return original(self, handle, cursor, *args, **kwargs)

    monkeypatch.setattr(FxEmbedClient, "get_profile_statuses", counting)

    exit_code = main([f"@{LIVE_HANDLE}", "-o", str(tmp_path), "--limit", str(TIMELINE_LIMIT)])

    assert exit_code == EXIT_OK
    assert len(cursors) > 1, f"expected more than one page request, got {len(cursors)}"
    metadata_files = list(tmp_path.rglob(METADATA_FILENAME))
    assert len(metadata_files) == 1, "expected exactly one metadata.json"
    tweets = json.loads(metadata_files[0].read_text(encoding="utf-8"))["tweets"]
    assert len({tweet["id"] for tweet in tweets}) == TIMELINE_LIMIT
    assert len(tweets) == TIMELINE_LIMIT

    raw_photo_urls = {
        photo["url"] for tweet in tweets for photo in (tweet.get("media") or {}).get("photos", [])
    }
    assert raw_photo_urls, "timeline produced no photos to check"
    listed = (metadata_files[0].parent / ARCHIVEBOT_URL_LIST_FILENAME).read_text(encoding="utf-8")
    missing = raw_photo_urls - set(listed.split())
    assert not missing, f"raw photo URLs missing from the output: {sorted(missing)[:3]}"


def test_live_syndication_photos_are_orig_and_download_nonempty(tmp_path: Path):
    """Syndication returns 20 ``?name=orig`` photos and each downloads non-empty."""
    tweet = SyndicationClient().fetch_tweet(PHOTO_TWEET_ID)

    assert tweet.fetch_source == "syndication"
    assert tweet.media is not None
    photos = tweet.media.photos
    assert len(photos) == EXPECTED_PHOTO_COUNT
    assert all(photo.url.endswith("?name=orig") for photo in photos)

    with httpx.Client(timeout=60.0, headers={"User-Agent": USER_AGENT}) as client:
        paths = ImageDownloader(client).download(str(tmp_path), photos)

    assert len(paths) == EXPECTED_PHOTO_COUNT
    assert all(Path(path).stat().st_size > 0 for path in paths)


def test_live_syndication_video_has_one_mp4_on_video_twimg():
    """The video fixture's Tweet maps to exactly one mp4 on video.twimg.com."""
    video_id = json.loads(VIDEO_FIXTURE.read_text(encoding="utf-8"))["id_str"]

    tweet = SyndicationClient().fetch_tweet(video_id)

    assert tweet.media is not None
    assert len(tweet.media.videos) == 1
    url = tweet.media.videos[0].url
    assert httpx.URL(url).host == "video.twimg.com"
    assert httpx.URL(url).path.endswith(".mp4")
