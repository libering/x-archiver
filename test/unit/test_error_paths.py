"""Error-path hardening found by probing real code paths.

Each case here was observed misbehaving before the fix:
* image download failures leaked raw httpx exceptions (CLI shows a traceback)
* the resolver accepted non-ASCII Unicode digits as a tweet id
* a URL containing a newline injected a second entry into the ArchiveBot list
"""

import httpx
import pytest

from x_archiver.errors import ApiFailureError, UnsafeContentError, UnsupportedInputError
from x_archiver.models import Photo
from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.video_url_list_writer import VideoUrlListWriter
from x_archiver.target_resolver import TargetResolver

PHOTO = Photo(
    type="photo", url="https://pbs.twimg.com/media/AAA.jpg?name=orig", width=1, height=1
)


def _downloader(handler) -> ImageDownloader:
    return ImageDownloader(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_download_http_error_is_an_archiver_error(tmp_path) -> None:
    downloader = _downloader(lambda request: httpx.Response(404))
    with pytest.raises(ApiFailureError, match="AAA.jpg"):
        downloader.download(str(tmp_path), [PHOTO])


def test_download_network_error_is_an_archiver_error(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiFailureError, match="AAA.jpg"):
        _downloader(handler).download(str(tmp_path), [PHOTO])


def test_download_does_not_follow_redirects_off_allow_list(tmp_path) -> None:
    redirect = httpx.Response(302, headers={"location": "http://169.254.169.254/x"})
    with pytest.raises(ApiFailureError):
        _downloader(lambda request: redirect).download(str(tmp_path), [PHOTO])


@pytest.mark.parametrize("raw", ["\u0663\u0664", "https://x.com/a/status/\u0663\u0664"])
def test_resolver_rejects_non_ascii_digits(raw: str) -> None:
    with pytest.raises(UnsupportedInputError):
        TargetResolver().resolve(raw)


@pytest.mark.parametrize("writer_cls", [ArchiveBotUrlListWriter])
@pytest.mark.parametrize(
    "bad",
    ["https://x.com/a/1\nhttps://evil.example/p", "https://x.com/a/1\rx", "https://x.com/a b"],
)
def test_url_list_rejects_embedded_whitespace(writer_cls, bad: str, tmp_path) -> None:
    with pytest.raises(UnsafeContentError):
        writer_cls().write(str(tmp_path), [bad])


def test_video_list_rejects_embedded_newline(tmp_path) -> None:
    with pytest.raises(UnsafeContentError):
        VideoUrlListWriter().write(str(tmp_path), [], ["https://x.com/a/1\nhttps://evil.example/p"])
