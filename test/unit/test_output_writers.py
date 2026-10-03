"""Unit tests for the output writers and per-target pathing (Task 10).

These tests exercise each artifact writer in isolation using pytest's
``tmp_path`` fixture for real on-disk output and an ``httpx.MockTransport`` for
the image downloader so no real network call is ever made. They lock in the
verified schema/behaviour decisions the design calls out:

* JSON metadata round-trips and carries the tweets + user (R1).
* image filenames derive from the URL media basename, collide-safe with a
  numeric index prefix, and the photo URL is used verbatim (no ``:orig`` /
  ``?name=orig`` re-append) (R7.1).
* the video URL list records video direct links + tweet URLs with NO download
  attempted (R7.2).
* the ArchiveBot list is one URL per line (R1.1).
* per-target subdir naming: ``<base>/<tweet_id>`` vs ``<base>/<screen_name>``
  (R1.2).

Validates: Requirements R1.1, R1.2, R7.1, R7.2
"""

import json
import os

import httpx
import pytest

from x_archiver.models import Photo, Tweet, User, Video
from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.json_writer import JsonWriter
from x_archiver.output.pathing import target_subdir
from x_archiver.output.video_url_list_writer import VideoUrlListWriter
from x_archiver.target_resolver import TweetTarget, UserTarget

ORIG_PHOTO_URL = "https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig"
SECOND_PHOTO_URL = "https://pbs.twimg.com/media/EEEEEEEEEEEEEEE.jpg?name=orig"
DIRECT_MP4_URL = "https://video.twimg.com/amplify_video/1/vid/720x1280/abc.mp4"


def _make_user() -> User:
    return User(screen_name="jack", name="jack", id="12")


def _make_tweet(author: User) -> Tweet:
    return Tweet(
        id="20",
        url="https://x.com/jack/status/20",
        text="just setting up my twttr",
        created_at="Tue Mar 21 20:50:14 +0000 2006",
        created_timestamp=1142974214,
        author=author,
    )


# --- JsonWriter (R1) --------------------------------------------------------


def test_json_writer_round_trips_tweets_and_user(tmp_path) -> None:
    """The JSON artifact round-trips and contains the tweets and the user (R1)."""
    user = _make_user()
    tweet = _make_tweet(user)
    subdir = str(tmp_path)

    path = JsonWriter().write(subdir, [tweet], user)

    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as handle:
        document = json.load(handle)
    assert len(document["tweets"]) == 1
    assert document["tweets"][0]["id"] == "20"
    assert document["tweets"][0]["author"]["screen_name"] == "jack"
    assert document["user"]["screen_name"] == "jack"


def test_json_writer_user_none_serializes_null(tmp_path) -> None:
    """A missing user profile serializes to a JSON null, keeping shape stable."""
    tweet = _make_tweet(_make_user())

    path = JsonWriter().write(str(tmp_path), [tweet], None)

    with open(path, encoding="utf-8") as handle:
        document = json.load(handle)
    assert document["user"] is None
    assert len(document["tweets"]) == 1


# --- ImageDownloader (R7.1) -------------------------------------------------


def _mock_image_client(seen_urls: list[str]) -> httpx.Client:
    """An httpx client that records requested URLs and returns fake bytes.

    Backed by ``httpx.MockTransport`` so the downloader performs no real
    network call; every request yields a small deterministic PNG-like payload.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(200, content=b"\x89PNG\r\n\x1a\nfake")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_image_filename_derived_from_basename_and_url_verbatim(tmp_path) -> None:
    """Filename comes from the URL basename; URL is fetched verbatim (R7.1)."""
    seen: list[str] = []
    downloader = ImageDownloader(client=_mock_image_client(seen))
    photo = Photo(type="photo", url=ORIG_PHOTO_URL, width=1200, height=900)

    written = downloader.download(str(tmp_path), [photo])

    assert len(written) == 1
    assert os.path.basename(written[0]) == "DHEXH7RV0AAUwKj.jpg"
    # The URL must be used exactly as returned (still carries ?name=orig),
    # never re-appended with :orig or a second ?name=orig (R7.1).
    assert seen == [ORIG_PHOTO_URL]
    assert seen[0].count("name=orig") == 1
    assert ":orig" not in seen[0]


def test_image_downloader_writes_file_content(tmp_path) -> None:
    """The downloaded bytes are written to the derived path."""
    downloader = ImageDownloader(client=_mock_image_client([]))
    photo = Photo(type="photo", url=ORIG_PHOTO_URL, width=1200, height=900)

    written = downloader.download(str(tmp_path), [photo])

    with open(written[0], "rb") as handle:
        assert handle.read() == b"\x89PNG\r\n\x1a\nfake"


def test_image_filename_collision_gets_index_prefix(tmp_path) -> None:
    """Two photos with the same basename each get a numeric index prefix."""
    seen: list[str] = []
    downloader = ImageDownloader(client=_mock_image_client(seen))
    # Same basename via different query strings -> a basename collision.
    url_a = "https://pbs.twimg.com/media/SAME.jpg?name=orig"
    url_b = "https://pbs.twimg.com/media/SAME.jpg?name=orig&variant=2"
    photos = [
        Photo(type="photo", url=url_a, width=100, height=100),
        Photo(type="photo", url=url_b, width=100, height=100),
    ]

    written = downloader.download(str(tmp_path), photos)

    names = [os.path.basename(p) for p in written]
    assert names == ["0_SAME.jpg", "1_SAME.jpg"]


def test_image_distinct_basenames_keep_bare_names(tmp_path) -> None:
    """Distinct basenames are kept as-is (no index prefix)."""
    downloader = ImageDownloader(client=_mock_image_client([]))
    photos = [
        Photo(type="photo", url=ORIG_PHOTO_URL, width=100, height=100),
        Photo(type="photo", url=SECOND_PHOTO_URL, width=100, height=100),
    ]

    written = downloader.download(str(tmp_path), photos)

    names = {os.path.basename(p) for p in written}
    assert names == {"DHEXH7RV0AAUwKj.jpg", "EEEEEEEEEEEEEEE.jpg"}


# --- VideoUrlListWriter (R7.2) ----------------------------------------------


def test_video_url_list_records_video_and_tweet_urls(tmp_path) -> None:
    """Video direct links and tweet URLs are listed; no download (R7.2)."""
    video = Video(
        type="video",
        url=DIRECT_MP4_URL,
        thumbnail_url="https://pbs.twimg.com/thumb.jpg",
        width=720,
        height=1280,
        format="video/mp4",
    )
    tweet_url = "https://x.com/jack/status/20"

    path = VideoUrlListWriter().write(str(tmp_path), [video], [tweet_url])

    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    assert lines == [DIRECT_MP4_URL, tweet_url]


def test_video_url_list_empty_writes_empty_file(tmp_path) -> None:
    """With no videos or tweet URLs the artifact is still created (empty)."""
    path = VideoUrlListWriter().write(str(tmp_path), [], [])

    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as handle:
        assert handle.read() == ""


# --- ArchiveBotUrlListWriter (R1.1) -----------------------------------------


def test_archivebot_list_is_one_url_per_line(tmp_path) -> None:
    """The ArchiveBot list writes exactly one URL per line (R1.1)."""
    urls = [
        "https://x.com/jack/status/20",
        "https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig",
    ]

    path = ArchiveBotUrlListWriter().write(str(tmp_path), urls)

    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    assert content.splitlines() == urls
    # Trailing newline so `!ao < file` reads the final URL cleanly.
    assert content.endswith("\n")


# --- pathing.target_subdir (R1.2) -------------------------------------------


def test_target_subdir_uses_tweet_id_for_tweet_target() -> None:
    """A TweetTarget maps to ``<base>/<tweet_id>`` (R1.2)."""
    subdir = target_subdir(os.path.join("out"), TweetTarget(tweet_id="20"))

    assert subdir == os.path.join("out", "20")


def test_target_subdir_uses_screen_name_for_user_target() -> None:
    """A UserTarget maps to ``<base>/<screen_name>`` (R1.2)."""
    subdir = target_subdir(os.path.join("out"), UserTarget(screen_name="jack"))

    assert subdir == os.path.join("out", "jack")


def test_target_subdir_rejects_unknown_target_type() -> None:
    """An unknown target type fails fast rather than guessing a path (R10.4)."""
    with pytest.raises(TypeError):
        target_subdir("out", object())  # type: ignore[arg-type]
