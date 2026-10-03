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

from x_archiver import archiver as archiver_module
from x_archiver import cli as cli_module
from x_archiver.archiver import Archiver, Writers
from x_archiver.backends.fxembed_backend import FxEmbedBackend
from x_archiver.cli import (
    EXIT_TIMELINE_NEEDS_ENHANCED,
    main,
)
from x_archiver.models import User
from x_archiver.output.image_downloader import ImageDownloader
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


# --- Scenario 2: no-cookie timeline notice (R4.2 / US-5) --------------------


class _FakeProfileBackend:
    """A backend whose profile fetch returns a User; timeline unsupported.

    Stands in for the login-free backend so the no-cookie UserTarget path writes
    a real profile artifact and prints the R4.2 notice — all without network.
    """

    def capabilities(self):  # pragma: no cover - not asserted
        return set()

    def fetch_tweet(self, tweet_id):  # pragma: no cover - unused
        raise AssertionError("not called")

    def fetch_user_profile(self, screen_name):
        return User(screen_name=screen_name, name="Naval", id="745273")

    def fetch_user_timeline(self, screen_name, limit):  # pragma: no cover - unused
        raise AssertionError("not called")


def test_user_target_without_cookies_prints_notice_and_exits_nonzero(
    tmp_path, monkeypatch, capsys
) -> None:
    """A no-cookie UserTarget writes the profile, prints the notice, exits non-zero.

    ``select_backend`` is patched to return a network-free fake backend, so the
    profile artifact is produced (R3.3) while ``main`` returns the enhanced-mode
    notice exit code and prints the actionable message (R4.2 / US-5).
    """
    monkeypatch.setattr(
        cli_module, "select_backend", lambda cookies_path=None: _FakeProfileBackend()
    )

    exit_code = main(["naval", "-o", str(tmp_path)])

    # Non-zero exit: the timeline request could not be satisfied login-free.
    assert exit_code == EXIT_TIMELINE_NEEDS_ENHANCED
    assert exit_code != 0

    # The enhanced-mode notice was printed (no crash, no silent failure).
    captured = capsys.readouterr()
    message = captured.err + captured.out
    assert "enhanced mode" in message.lower()
    assert "--cookies" in message

    # The login-free profile artifact was still delivered (R3.3).
    profile_metadata = os.path.join(str(tmp_path), "naval", "metadata.json")
    assert os.path.isfile(profile_metadata)
    document = json.loads(_read(profile_metadata))
    assert document["user"]["screen_name"] == "naval"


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
