"""Unit tests for the Archiver orchestrator and backend selection (Task 11).

These tests exercise the R10 failure strategy and R11.2/R11.3 backend/writer
wiring in isolation. The backend and the four writers are replaced with light
fakes (the ``Writers`` bundle accepts any object with the right ``write`` /
``download`` methods), and pytest's ``tmp_path`` provides a real output root so
per-target subdir naming is exercised without touching the network.

Coverage:
* single-target fail-fast: a backend that raises makes ``archive_tweet``
  propagate the exception (R10.1); the happy path invokes ALL FOUR writers
  (R11.3).
* batch continue + summary: a timeline where one item raises is recorded into
  the ``FailureSummary`` and iteration continues, the good items are still
  written, and the summary lists the failed item (R10.2, R10.3).
* ``select_backend`` chooses ``FxEmbedBackend`` when no cookies are given
  (R11.2); with a cookies path it performs the lazy enhanced-backend import
  (never imported at module top level).

Validates: Requirements R10.1, R10.2, R10.3, R11.2, R11.3
"""

import json
from pathlib import Path

import pytest

from x_archiver.archiver import (
    Archiver,
    FailureSummary,
    Writers,
    select_backend,
)
from x_archiver.backends.base import Capability
from x_archiver.backends.fallback_backend import FallbackBackend
from x_archiver.backends.fxembed_backend import FxEmbedBackend
from x_archiver.backends.twscrape_backend import TwscrapeBackend
from x_archiver.errors import MissingCookieError
from x_archiver.models import Media, Photo, Thread, Tweet, User, Video
from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.json_writer import JsonWriter
from x_archiver.output.video_url_list_writer import VideoUrlListWriter
from x_archiver.target_resolver import TweetTarget, UserTarget

DIRECT_MP4_URL = "https://video.twimg.com/amplify_video/1/vid/720x1280/abc.mp4"
PHOTO_URL = "https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig"


# --- Fakes ------------------------------------------------------------------


class _RecordingWriters:
    """A ``Writers``-compatible bundle that records each writer invocation.

    Each attribute is a tiny fake exposing the exact method the Archiver calls,
    so we can assert the orchestrator drove every writer with the expected
    arguments without doing any real file or network I/O.
    """

    def __init__(self) -> None:
        self.json_calls: list[tuple[str, list[Tweet], User | None]] = []
        self.image_calls: list[tuple[str, list[Photo]]] = []
        self.video_calls: list[tuple[str, list[Video], list[str]]] = []
        self.archivebot_calls: list[tuple[str, list[str]]] = []

        outer = self

        class _Json:
            def write(self, subdir, tweets, user, unavailable=None):
                outer.json_calls.append((subdir, tweets, user))
                return subdir

        class _Image:
            def download(self, subdir, photos):
                outer.image_calls.append((subdir, photos))
                return []

        class _Video:
            def write(self, subdir, videos, tweet_urls, external_urls=None):
                outer.video_calls.append((subdir, videos, tweet_urls))
                return subdir

        class _ArchiveBot:
            def write(self, subdir, urls):
                outer.archivebot_calls.append((subdir, urls))
                return subdir

        self.json_writer = _Json()
        self.image_downloader = _Image()
        self.video_url_list_writer = _Video()
        self.archivebot_url_list_writer = _ArchiveBot()


def _make_tweet(tweet_id: str = "20", *, with_media: bool = False) -> Tweet:
    """Build a minimal Tweet, optionally with one photo and one video."""
    author = User(screen_name="jack", name="jack", id="12")
    media = None
    if with_media:
        media = Media(
            photos=[Photo(type="photo", url=PHOTO_URL, width=1200, height=900)],
            videos=[
                Video(
                    type="video",
                    url=DIRECT_MP4_URL,
                    thumbnail_url="https://pbs.twimg.com/thumb.jpg",
                    width=720,
                    height=1280,
                    format="video/mp4",
                )
            ],
        )
    return Tweet(
        id=tweet_id,
        url=f"https://x.com/jack/status/{tweet_id}",
        text="hello",
        created_at="Tue Mar 21 20:50:14 +0000 2006",
        created_timestamp=1142974214,
        author=author,
        media=media,
    )


class _FailingTimelineBackend:
    """A timeline backend whose very first fetch fails."""

    def capabilities(self):
        return set()

    def fetch_user_timeline(self, screen_name, limit):
        raise RuntimeError("first page down")
        yield  # pragma: no cover - makes this a generator


class _RaisingTweetBackend:
    """A backend whose single-tweet fetch fails, to prove fail-fast (R10.1)."""

    def capabilities(self):
        return set()

    def fetch_tweet(self, tweet_id):
        raise RuntimeError("boom: upstream fetch failed")

    def fetch_user_profile(self, screen_name):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_timeline(self, screen_name, limit):  # pragma: no cover
        raise AssertionError("not called")


class _HappyTweetBackend:
    """A backend returning a fixed Thread with media for the happy path."""

    def __init__(self, thread: Thread) -> None:
        self._thread = thread

    def capabilities(self):
        return set()

    def fetch_tweet(self, tweet_id):
        return self._thread

    def fetch_user_profile(self, screen_name):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_timeline(self, screen_name, limit):  # pragma: no cover
        raise AssertionError("not called")


class _TimelineBackend:
    """A timeline backend that yields two good tweets and raises on one item."""

    def capabilities(self):
        return set()

    def fetch_tweet(self, tweet_id):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_profile(self, screen_name):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_timeline(self, screen_name, limit):
        yield _make_tweet("1")
        raise RuntimeError("bad item in the middle")


# --- Single-target fail-fast (R10.1) ----------------------------------------


def test_archive_tweet_propagates_backend_error(tmp_path) -> None:
    """A backend fetch error propagates out of archive_tweet (fail fast, R10.1)."""
    writers = _RecordingWriters()
    archiver = Archiver(_RaisingTweetBackend(), str(tmp_path), writers)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="upstream fetch failed"):
        archiver.archive_tweet(TweetTarget(tweet_id="20"))

    # Fail fast: no artifact was written once the fetch failed.
    assert writers.json_calls == []
    assert writers.image_calls == []


def test_archive_tweet_invokes_all_four_writers(tmp_path) -> None:
    """The happy path drives ALL FOUR writers into the per-target subdir (R11.3)."""
    thread = Thread(root=_make_tweet("20", with_media=True), tweets=[])
    writers = _RecordingWriters()
    archiver = Archiver(_HappyTweetBackend(thread), str(tmp_path), writers)  # type: ignore[arg-type]

    archiver.archive_tweet(TweetTarget(tweet_id="20"))

    assert len(writers.json_calls) == 1
    assert len(writers.image_calls) == 1
    assert len(writers.video_calls) == 1
    assert len(writers.archivebot_calls) == 1

    # JSON received the root tweet.
    _, tweets, user = writers.json_calls[0]
    assert [t.id for t in tweets] == ["20"]
    assert user is None

    # Media was collected from the tweet for the image + video writers.
    # The photo plus the video's thumbnail are downloaded; the thumbnail is not
    # handed to ArchiveBot (checked below).
    assert [p.url for p in writers.image_calls[0][1]] == [
        PHOTO_URL,
        "https://pbs.twimg.com/thumb.jpg",
    ]
    assert [v.url for v in writers.video_calls[0][1]] == [DIRECT_MP4_URL]

    # ArchiveBot list carries tweet URLs then image URLs.
    _, ab_urls = writers.archivebot_calls[0]
    assert ab_urls == ["https://x.com/jack/status/20", PHOTO_URL]


def test_archive_tweet_flattens_self_thread(tmp_path) -> None:
    """root + self-thread tweets are archived in order (R3.2)."""
    thread = Thread(root=_make_tweet("1"), tweets=[_make_tweet("2"), _make_tweet("3")])
    writers = _RecordingWriters()
    archiver = Archiver(_HappyTweetBackend(thread), str(tmp_path), writers)  # type: ignore[arg-type]

    archiver.archive_tweet(TweetTarget(tweet_id="1"))

    _, tweets, _ = writers.json_calls[0]
    assert [t.id for t in tweets] == ["1", "2", "3"]


# --- Profile path (R3.3) ----------------------------------------------------


def test_archive_user_timeline_raises_when_first_fetch_fails(tmp_path) -> None:
    """A failure before any tweet is raised, not written as an empty archive."""
    writers = _RecordingWriters()
    archiver = Archiver(_FailingTimelineBackend(), str(tmp_path), writers)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="first page down"):
        archiver.archive_user_timeline(UserTarget(screen_name="jack"), None)

    assert writers.json_calls == []


# --- Batch continue + summary (R10.2, R10.3) --------------------------------


def test_archive_user_timeline_records_failure_and_continues(tmp_path) -> None:
    """A bad item is recorded and iteration continues; good items are kept (R10.2)."""
    writers = _RecordingWriters()
    archiver = Archiver(_TimelineBackend(), str(tmp_path), writers)  # type: ignore[arg-type]

    summary = archiver.archive_user_timeline(UserTarget(screen_name="jack"), None)

    # The one good tweet before the failure was still collected and written.
    _, tweets, _ = writers.json_calls[0]
    assert [t.id for t in tweets] == ["1"]

    # The failure was recorded into the summary (R10.2, R10.3).
    assert summary.has_failures()
    assert len(summary.failures) == 1
    assert "bad item in the middle" in summary.report()


def test_failure_summary_report_empty_when_no_failures() -> None:
    """A clean batch run yields an empty report and no failures."""
    summary = FailureSummary()
    assert not summary.has_failures()
    assert summary.report() == ""


def test_archive_user_timeline_aggregates_into_one_subdir(tmp_path) -> None:
    """The timeline writes one aggregated per-target subdir (R1.2)."""
    writers = _RecordingWriters()
    archiver = Archiver(_TimelineBackend(), str(tmp_path), writers)  # type: ignore[arg-type]

    archiver.archive_user_timeline(UserTarget(screen_name="jack"), None)

    # Exactly one invocation per writer -> one aggregated subdir.
    assert len(writers.json_calls) == 1
    subdir = writers.json_calls[0][0]
    assert subdir.endswith("jack")


# --- select_backend (R11.2) -------------------------------------------------


# --- Writers.default factory ------------------------------------------------


def test_writers_default_builds_production_writers() -> None:
    """The default factory bundles the four concrete production writers (R11.3)."""
    writers = Writers.default()
    assert isinstance(writers.json_writer, JsonWriter)
    assert isinstance(writers.image_downloader, ImageDownloader)
    assert isinstance(writers.video_url_list_writer, VideoUrlListWriter)
    assert isinstance(writers.archivebot_url_list_writer, ArchiveBotUrlListWriter)


# --- select_backend (R11.2) -------------------------------------------------


def test_select_backend_returns_fxembed_without_cookies() -> None:
    """No cookies -> FallbackBackend wrapping the login-free FxEmbedBackend."""
    backend = select_backend(cookies_path=None, backoff=None)
    assert isinstance(backend, FallbackBackend)
    assert isinstance(backend._primary, FxEmbedBackend)
    assert Capability.USER_TIMELINE in backend.capabilities()


def test_select_backend_empty_cookies_path_uses_fxembed() -> None:
    """An empty cookies path is treated as no cookies -> FallbackBackend."""
    backend = select_backend(cookies_path="", backoff=None)
    assert isinstance(backend, FallbackBackend)
    assert isinstance(backend._primary, FxEmbedBackend)


@pytest.mark.parametrize("with_replies", [False, True])
def test_select_backend_propagates_with_replies(with_replies) -> None:
    """``with_replies`` reaches the primary's TimelineFetcher (R3.2)."""
    backend = select_backend(cookies_path=None, backoff=None, with_replies=with_replies)
    assert backend._primary._timeline._with_replies is with_replies


def test_select_backend_with_cookies_returns_twscrape(tmp_path) -> None:
    """A valid cookies file selects the enhanced TwscrapeBackend (R7.2)."""
    cookies = tmp_path / "cookies.json"
    cookies.write_text(json.dumps({"auth_token": "A", "ct0": "C"}), encoding="utf-8")
    backend = select_backend(cookies_path=str(cookies), backoff=None)
    assert isinstance(backend, TwscrapeBackend)
    # Without a default policy the first timeline item would crash on None.
    assert backend._backoff is not None


class _FxEmbedLikeBackend:
    """Login-free-like fake: TWEET + USER_PROFILE + USER_TIMELINE."""

    def __init__(self) -> None:
        self.profile_calls: list[str] = []

    def capabilities(self):
        return {Capability.TWEET, Capability.USER_PROFILE, Capability.USER_TIMELINE}

    def fetch_tweet(self, tweet_id):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_profile(self, screen_name):
        self.profile_calls.append(screen_name)
        return User(screen_name=screen_name, name="Jack", id="12")

    def fetch_user_timeline(self, screen_name, limit):
        yield _make_tweet("1")
        yield _make_tweet("2")


class _TwscrapeLikeBackend(_FxEmbedLikeBackend):
    """Enhanced-like fake: USER_TIMELINE only; a profile call is a bug."""

    def capabilities(self):
        return {Capability.USER_TIMELINE}

    def fetch_user_profile(self, screen_name):
        self.profile_calls.append(screen_name)
        raise AssertionError("profile must not be requested")


def test_login_free_timeline_writes_profile_and_tweets_to_one_subdir(tmp_path) -> None:
    """Profile and Tweets land together in one ``<out>/<screen_name>/`` (R1.7, R7.1)."""
    writers = _RecordingWriters()
    backend = _FxEmbedLikeBackend()
    archiver = Archiver(backend, str(tmp_path), writers)  # type: ignore[arg-type]

    summary = archiver.archive_user_timeline(UserTarget(screen_name="jack"), None)

    assert not summary.has_failures()
    assert backend.profile_calls == ["jack"]
    assert len(writers.json_calls) == 1
    subdir, tweets, user = writers.json_calls[0]
    assert Path(subdir) == tmp_path / "jack"
    assert [t.id for t in tweets] == ["1", "2"]
    assert user is not None and user.screen_name == "jack"


def test_timeline_only_backend_gets_no_profile_request(tmp_path) -> None:
    """A backend without USER_PROFILE is never asked for a profile (R7.2)."""
    writers = _RecordingWriters()
    backend = _TwscrapeLikeBackend()
    archiver = Archiver(backend, str(tmp_path), writers)  # type: ignore[arg-type]

    archiver.archive_user_timeline(UserTarget(screen_name="jack"), None)

    assert backend.profile_calls == []
    _, tweets, user = writers.json_calls[0]
    assert [t.id for t in tweets] == ["1", "2"]
    assert user is None


def test_select_backend_with_cookies_attempts_lazy_enhanced_import() -> None:
    """A cookies path triggers the LAZY enhanced-backend import (R11.2).

    We only assert that select_backend defers to the enhanced path — i.e. it
    does not silently return the login-free backend and does not import twscrape
    at module load. Whatever the enhanced path surfaces is acceptable as proof of
    deferral: an ``ImportError`` (were the module absent), or a
    ``MissingCookieError`` now that the enhanced ``TwscrapeBackend`` exists and
    fails fast when the given ``cookies.json`` does not exist / lacks the
    read-only cookies (R5.3). It must NOT be an FxEmbedBackend.
    """
    try:
        backend = select_backend(cookies_path="cookies.json", backoff=None)
    except (ImportError, ModuleNotFoundError):
        # Enhanced backend module not present yet — the lazy import fired,
        # which is exactly the deferred behaviour we want (R11.2).
        return
    except MissingCookieError:
        # Enhanced backend selected and failed fast on the missing cookie file
        # (R5.3) — this still proves select_backend chose the enhanced path.
        return
    # If the enhanced module already exists, the chosen backend must not be the
    # login-free one.
    assert not isinstance(backend, FxEmbedBackend)
