"""Integration test: the login-free full chain end to end (Task 12 milestone).

This is the MVP milestone test. It exercises the whole login-free path — CLI /
Archiver -> FxEmbedBackend -> mappers -> the four writers -> on-disk artifacts —
WITHOUT any real network access, so the login-free chain is proven runnable and
demonstrable end to end (US-1, R1, R2, R3, R4.2, R12.4).

Two scenarios are covered:

1. **TweetTarget -> four artifacts.** A fake ``FxEmbedClient`` returns a small
   inline **v2 thread envelope** carrying media (a photo and a video) so the
   image and video writers are both exercised. The client is injected into a
   real ``FxEmbedBackend``, which is injected into a real ``Archiver`` built with
   the production ``Writers`` — except the ``ImageDownloader`` is backed by an
   ``httpx.MockTransport`` so the photo "download" makes no network call. We then
   assert all four artifact files exist in the per-target subdir with the
   expected content (metadata has the tweet, the video URL list and ArchiveBot
   list are present, and the image file was written from mocked bytes).

2. **No-cookie timeline notice.** ``main`` is invoked for a ``UserTarget`` with
   no cookies. ``select_backend`` is monkeypatched to return a fake backend whose
   ``fetch_user_profile`` yields a ``User`` (so the profile artifact is written
   with no network), and we assert ``main`` returns a NON-ZERO exit code and
   prints the enhanced-mode notice to stderr (R4.2 / US-5): no crash, no silent
   failure, profile still delivered.

Validates: Requirements R1.1, R1.2, R2, R3, R4.2, R12.4
"""

import json
import os

import httpx
import pytest

from x_archiver import archiver as archiver_module
from x_archiver import cli as cli_module
from x_archiver.archiver import Archiver, Writers
from x_archiver.backends.fallback_backend import FallbackBackend
from x_archiver.backends.fxembed_backend import FxEmbedBackend
from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.backends.fxembed_timeline import TimelineFetcher
from x_archiver.backends.syndication_client import SyndicationClient
from x_archiver.cli import main
from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.json_writer import JsonWriter
from x_archiver.output.video_url_list_writer import VideoUrlListWriter
from x_archiver.target_resolver import TweetTarget

TWEET_ID = "1002103360646823936"
PHOTO_BASENAME = "DHEXH7RV0AAUwKj.jpg"
PHOTO_URL = f"https://pbs.twimg.com/media/{PHOTO_BASENAME}?name=orig"
VIDEO_URL = "https://video.twimg.com/amplify_video/1/vid/720x1280/clip.mp4"
FAKE_IMAGE_BYTES = b"\x89PNG\r\n\x1a\nfake-image-bytes"


# --- Fixtures / fakes -------------------------------------------------------


def _v2_author() -> dict:
    """A minimal v2 author sub-object shared by the root and self-thread tweet."""
    return {
        "screen_name": "naval",
        "name": "Naval",
        "id": "745273",
        "followers": 4076693,
        "verification": {"verified": True, "type": "individual"},
        "avatar_url": "https://pbs.twimg.com/profile_images/naval.jpg",
    }


def _v2_status(tweet_id: str, text: str, *, with_media: bool, reply_to: str | None) -> dict:
    """Build one v2 thread element, optionally carrying a photo + a video.

    Media is attached only to the root so the assertions can pin exact counts;
    the shape mirrors the live v2 envelope (``reposts``/``embed_card`` naming,
    object-form ``replying_to``) so the real mappers are exercised, not stubbed.
    """
    media: dict = {}
    if with_media:
        media = {
            "photos": [
                {"type": "photo", "url": PHOTO_URL, "width": 1200, "height": 900}
            ],
            "videos": [
                {
                    "type": "video",
                    "url": VIDEO_URL,
                    "thumbnail_url": "https://pbs.twimg.com/thumb.jpg",
                    "width": 720,
                    "height": 1280,
                    "format": "video/mp4",
                    "duration": 12.5,
                }
            ],
        }
    replying_to = None
    if reply_to is not None:
        replying_to = {
            "screen_name": "naval",
            "status": reply_to,
            "url": f"https://x.com/naval/status/{reply_to}",
            "profile_url": "https://x.com/naval",
        }
    return {
        "type": "status",
        "id": tweet_id,
        "url": f"https://x.com/naval/status/{tweet_id}",
        "text": text,
        "raw_text": {"text": text, "display_text_range": [0, len(text)], "facets": []},
        "author": _v2_author(),
        "created_at": "Thu May 31 08:23:54 +0000 2018",
        "created_timestamp": 1527755034,
        "lang": "en",
        "replies": 10,
        "reposts": 20,
        "likes": 30,
        "bookmarks": 5,
        "quotes": 2,
        "views": 1000,
        "embed_card": "tweet",
        "is_note_tweet": False,
        "community_note": None,
        "replying_to": replying_to,
        "media": media,
    }


def _v2_thread_envelope() -> dict:
    """A small v2 ``{ status, thread, author, code }`` envelope with media.

    ``thread[0]`` duplicates the root (per the verified v2 shape); ``thread[1]``
    is a self-thread reply, so the mapped ``Thread`` has one root + one extra
    tweet, and the root carries the photo/video the writers must handle.
    """
    root = _v2_status(TWEET_ID, "How to Get Rich:", with_media=True, reply_to=None)
    reply = _v2_status(
        "1002103497725173760", "Seek wealth, not money.", with_media=False, reply_to=TWEET_ID
    )
    return {"code": 200, "status": root, "author": _v2_author(), "thread": [root, reply]}


class _FakeFxEmbedClient:
    """A fake ``FxEmbedClient`` returning canned envelopes; no network (US-1)."""

    def __init__(self, thread_envelope: dict) -> None:
        self._thread_envelope = thread_envelope

    def get_thread_v2(self, tweet_id: str) -> dict:
        """Return the seeded v2 thread envelope for any tweet id."""
        return self._thread_envelope

    def get_user(self, screen_name: str) -> dict:  # pragma: no cover - unused here
        raise AssertionError("get_user is not exercised by the tweet-chain test")


def _mock_image_downloader() -> ImageDownloader:
    """An ImageDownloader whose httpx client is backed by a MockTransport.

    Every GET returns fixed bytes, so the image "download" is fully offline
    while still writing a real file to disk from the returned content (R7.1).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=FAKE_IMAGE_BYTES)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ImageDownloader(client=client)


# --- Scenario 1: TweetTarget -> four artifacts ------------------------------


def test_tweet_target_produces_four_artifacts(tmp_path) -> None:
    """The login-free tweet chain writes all four artifacts offline (US-1, R1).

    Real FxEmbedBackend + real Archiver + real writers, with only the network
    edges faked (canned client, mocked image transport). Asserts the per-target
    subdir holds the four artifacts with the expected content.
    """
    backend = FxEmbedBackend(client=_FakeFxEmbedClient(_v2_thread_envelope()))
    writers = Writers.default()
    writers.image_downloader = _mock_image_downloader()
    archiver = Archiver(backend, str(tmp_path), writers)

    archiver.archive_tweet(TweetTarget(tweet_id=TWEET_ID))

    subdir = os.path.join(str(tmp_path), TWEET_ID)
    metadata_path = os.path.join(subdir, "metadata.json")
    video_list_path = os.path.join(subdir, "video-urls.txt")
    archivebot_path = os.path.join(subdir, "archivebot-urls.txt")
    image_path = os.path.join(subdir, PHOTO_BASENAME)

    # All four artifact files exist (R1.1) in the per-target subdir (R1.2).
    assert os.path.isfile(metadata_path)
    assert os.path.isfile(video_list_path)
    assert os.path.isfile(archivebot_path)
    assert os.path.isfile(image_path)

    # metadata.json carries the root tweet + the self-thread reply, in order.
    document = json.loads(_read(metadata_path))
    assert [t["id"] for t in document["tweets"]] == [TWEET_ID, "1002103497725173760"]
    assert document["tweets"][0]["author"]["screen_name"] == "naval"
    assert document["user"] is None

    # The video URL list records the direct mp4 link (no download) then tweets.
    video_lines = _read(video_list_path).splitlines()
    assert VIDEO_URL in video_lines
    assert f"https://x.com/naval/status/{TWEET_ID}" in video_lines

    # The ArchiveBot list carries tweet URLs and the photo page URL (R1.1).
    archivebot_lines = _read(archivebot_path).splitlines()
    assert f"https://x.com/naval/status/{TWEET_ID}" in archivebot_lines
    assert PHOTO_URL in archivebot_lines

    # The image was written verbatim from the mocked transport bytes (R7.1):
    # the ?name=orig URL is used as-is and the basename becomes the filename.
    with open(image_path, "rb") as handle:
        assert handle.read() == FAKE_IMAGE_BYTES


def test_tweet_target_photo_url_kept_verbatim(tmp_path) -> None:
    """The saved image filename is the media basename, proving ?name=orig kept (R7.1).

    A filename equal to the bare basename (no ``:orig`` re-appended, query
    dropped) confirms the downloader used the ``?name=orig`` URL verbatim.
    """
    backend = FxEmbedBackend(client=_FakeFxEmbedClient(_v2_thread_envelope()))
    writers = Writers.default()
    writers.image_downloader = _mock_image_downloader()
    Archiver(backend, str(tmp_path), writers).archive_tweet(
        TweetTarget(tweet_id=TWEET_ID)
    )

    subdir = os.path.join(str(tmp_path), TWEET_ID)
    files = os.listdir(subdir)
    assert PHOTO_BASENAME in files
    # The ?name=orig marker must never leak into the saved filename.
    assert not any("name=orig" in name for name in files)


# --- Scenario 2: login-free user timeline (R1.1, R2.4, R2.5, R3.3, R6.2, R7.1) ---

SPIKE_DIR = os.path.join(os.path.dirname(__file__), "..", "spike-samples")
TIMELINE_HANDLE = "dinkin_flickaa"


def _load_spike(name: str) -> dict:
    """Load a live-captured fixture from ``test/spike-samples``."""
    with open(os.path.join(SPIKE_DIR, name), encoding="utf-8") as handle:
        return json.load(handle)


class _TimelineServer:
    """Mock FxEmbed transport serving the page-1 and profile fixtures.

    Records every request so tests can assert which routes were hit and with
    which query parameters. Page 1 has a ``cursor.bottom``; a ``--limit`` below
    the page size means page 2 is never requested.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self._page = _load_spike("timeline-page-1.json")
        self._profile = _load_spike("user-profile.json")

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/statuses"):
            return httpx.Response(200, json=self._page)
        if path.startswith("/2/"):
            raise AssertionError(f"unexpected thread/other route: {path}")
        return httpx.Response(200, json=self._profile)


def _patch_login_free_chain(monkeypatch) -> _TimelineServer:
    """Wire the real login-free chain to mock transports: no network, no sleep.

    ``select_backend`` is replaced by a factory building the production
    ``FallbackBackend(FxEmbedBackend)`` over a MockTransport client with a no-op
    sleeper; ``Writers.default`` gets a mock-backed image downloader.
    """
    server = _TimelineServer()
    sleeps: list[float] = []

    def fake_select_backend(cookies_path=None, backoff=None, with_replies=False):
        client = FxEmbedClient(
            client=httpx.Client(
                base_url=FxEmbedClient.BASE, transport=httpx.MockTransport(server)
            ),
            sleeper=sleeps.append,
        )
        timeline = TimelineFetcher(
            client, with_replies=with_replies, sleeper=sleeps.append
        )
        return FallbackBackend(
            FxEmbedBackend(client=client, with_replies=with_replies, timeline=timeline)
        )

    def fake_default_writers() -> Writers:
        writers = Writers(
            json_writer=JsonWriter(),
            image_downloader=_mock_image_downloader(),
            video_url_list_writer=VideoUrlListWriter(),
            archivebot_url_list_writer=ArchiveBotUrlListWriter(),
        )
        return writers

    monkeypatch.setattr(cli_module, "select_backend", fake_select_backend)
    monkeypatch.setattr(Writers, "default", staticmethod(fake_default_writers))
    return server


def test_user_target_login_free_writes_profile_and_tweets(
    tmp_path, monkeypatch
) -> None:
    """A cookie-less UserTarget exits 0 and writes the profile and Tweets.

    Only the HTTP transport is mocked; backend, mappers, and writers are real.
    Limit 5 keeps the run inside page 1, so no inter-page sleep is needed.
    """
    server = _patch_login_free_chain(monkeypatch)

    exit_code = main([TIMELINE_HANDLE, "--limit", "5", "-o", str(tmp_path)])

    assert exit_code == 0
    metadata_path = os.path.join(str(tmp_path), TIMELINE_HANDLE, "metadata.json")
    assert os.path.isfile(metadata_path)
    document = json.loads(_read(metadata_path))
    assert document["user"] is not None
    assert document["user"]["screen_name"] == "NASA"  # from the profile fixture
    assert len(document["tweets"]) == 5
    # No thread route is touched by a timeline run (R6.2).
    assert all(r.url.path.endswith(("/statuses", "/" + TIMELINE_HANDLE))
               for r in server.requests)
    assert all("with_replies" not in r.url.params for r in server.requests)


def test_limit_zero_is_argparse_error_and_writes_nothing(
    tmp_path, monkeypatch, capsys
) -> None:
    """``--limit 0`` is rejected by argparse (exit 2) before anything is written."""
    server = _patch_login_free_chain(monkeypatch)

    with pytest.raises(SystemExit) as excinfo:
        main([TIMELINE_HANDLE, "--limit", "0", "-o", str(tmp_path)])

    assert excinfo.value.code != 0
    assert "positive integer" in capsys.readouterr().err
    assert os.listdir(str(tmp_path)) == []
    assert server.requests == []


def test_limit_negative_is_argparse_error_and_writes_nothing(
    tmp_path, monkeypatch, capsys
) -> None:
    """``--limit -1`` is rejected by argparse (exit 2) before anything is written."""
    server = _patch_login_free_chain(monkeypatch)

    with pytest.raises(SystemExit) as excinfo:
        main([TIMELINE_HANDLE, "--limit=-1", "-o", str(tmp_path)])

    assert excinfo.value.code != 0
    assert "positive integer" in capsys.readouterr().err
    assert os.listdir(str(tmp_path)) == []
    assert server.requests == []


def test_with_replies_sends_with_replies_true(tmp_path, monkeypatch) -> None:
    """``--with-replies`` makes the statuses request carry ``with_replies=true``."""
    server = _patch_login_free_chain(monkeypatch)

    exit_code = main(
        [TIMELINE_HANDLE, "--limit", "3", "--with-replies", "-o", str(tmp_path)]
    )

    assert exit_code == 0
    statuses = [r for r in server.requests if r.url.path.endswith("/statuses")]
    assert statuses
    assert all(r.url.params.get("with_replies") == "true" for r in statuses)

def test_tweet_target_falls_back_to_syndication_when_fxembed_500(
    tmp_path, monkeypatch
) -> None:
    """FxEmbed 500 -> syndication photo fixture: exit 0, 20 photos, source tagged.

    Both transports are mocks and the FxEmbed sleeper is a no-op, so the run
    touches no network and never sleeps (R8.1, R8.4, R9.2, R11.1).
    """
    syndication_payload = _load_spike("syndication-photos.json")
    tweet_id = syndication_payload["id_str"]
    fx_requests: list[httpx.Request] = []
    syndication_requests: list[httpx.Request] = []

    def fx_handler(request: httpx.Request) -> httpx.Response:
        fx_requests.append(request)
        return httpx.Response(500, json={"code": 500, "message": "API_FAIL"})

    def syndication_handler(request: httpx.Request) -> httpx.Response:
        syndication_requests.append(request)
        return httpx.Response(200, json=syndication_payload)

    def fake_select_backend(cookies_path=None, backoff=None, with_replies=False):
        fx_client = FxEmbedClient(
            client=httpx.Client(
                base_url=FxEmbedClient.BASE, transport=httpx.MockTransport(fx_handler)
            ),
            sleeper=lambda _seconds: None,
        )
        syndication = SyndicationClient(
            client=httpx.Client(transport=httpx.MockTransport(syndication_handler))
        )
        return FallbackBackend(FxEmbedBackend(client=fx_client), fallback=syndication)

    monkeypatch.setattr(cli_module, "select_backend", fake_select_backend)
    monkeypatch.setattr(
        Writers,
        "default",
        staticmethod(
            lambda: Writers(
                json_writer=JsonWriter(),
                image_downloader=_mock_image_downloader(),
                video_url_list_writer=VideoUrlListWriter(),
                archivebot_url_list_writer=ArchiveBotUrlListWriter(),
            )
        ),
    )

    exit_code = main([tweet_id, "-o", str(tmp_path)])

    assert exit_code == 0
    assert fx_requests, "FxEmbed must be tried first"
    assert len(syndication_requests) == 1
    document = json.loads(_read(os.path.join(str(tmp_path), tweet_id, "metadata.json")))
    root = document["tweets"][0]
    assert root["fetch_source"] == "syndication"
    assert len(root["media"]["photos"]) == 20
    assert all(p["url"].startswith("https://") for p in root["media"]["photos"])


def test_select_backend_is_reachable_from_cli() -> None:
    """The CLI imports the real ``select_backend`` (guards against a broken wire).

    A cheap sanity check that the CLI references the orchestrator's
    ``select_backend`` symbol, so the monkeypatch above targets the right seam.
    """
    assert cli_module.select_backend is archiver_module.select_backend


# --- Helpers ----------------------------------------------------------------


def _read(path: str) -> str:
    """Read a UTF-8 text artifact for assertion (small files only)."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()
