"""Video thumbnails are downloaded; external media URLs are recorded.

Decisions: a thumbnail (own, GIF or quoted video) is downloaded with the other
images but is NOT put in the ArchiveBot list; an external-media URL (for example a
YouTube embed) is recorded as given in the video URL list, on any site, and is
never added to the ArchiveBot list (not even with ``--include-video``).
"""

from x_archiver.archiver import Archiver, Writers
from x_archiver.models import Media, Photo, Thread, Tweet, User, Video
from x_archiver.target_resolver import TweetTarget

THUMB = "https://pbs.twimg.com/media/THUMB1.jpg"
QUOTED_THUMB = "https://pbs.twimg.com/amplify_video_thumb/9/img/QTHUMB.jpg"
GIF_THUMB = "https://pbs.twimg.com/tweet_video_thumb/GTHUMB.jpg"
YOUTUBE = "https://www.youtube.com/embed/5VSwaUXtPIE"
TWEET_URL = "https://x.com/u/status/1"


def _video(thumb: str, kind: str = "video") -> Video:
    return Video(
        type=kind,
        url="https://video.twimg.com/v.mp4",
        thumbnail_url=thumb,
        width=1,
        height=1,
        format="video/mp4",
    )


def _tweet(media: Media | None = None, quote_media: Media | None = None) -> Tweet:
    return Tweet(
        id="1",
        url=TWEET_URL,
        text="t",
        created_at="x",
        created_timestamp=1,
        author=User(screen_name="u", name="U"),
        media=media,
        quote_media=quote_media,
    )


class _RecordingImages:
    def __init__(self) -> None:
        self.photos: list[Photo] = []

    def download(self, subdir, photos):
        self.photos = list(photos)
        return []


def _run(tmp_path, tweet: Tweet, **kwargs):
    class _Backend:
        def fetch_tweet(self, tweet_id):
            return Thread(root=tweet)

    images = _RecordingImages()
    writers = Writers.default()
    writers.image_downloader = images
    Archiver(_Backend(), str(tmp_path), writers, **kwargs).archive_tweet(TweetTarget("1"))
    out = tmp_path / "1"
    lines = lambda name: (out / name).read_text(encoding="utf-8").splitlines()  # noqa: E731
    return [p.url for p in images.photos], lines("archivebot-urls.txt"), lines("video-urls.txt")


def test_video_thumbnail_is_downloaded(tmp_path) -> None:
    downloaded, _, _ = _run(tmp_path, _tweet(Media(videos=[_video(THUMB)])))
    assert THUMB in downloaded


def test_gif_thumbnail_is_downloaded(tmp_path) -> None:
    downloaded, _, _ = _run(tmp_path, _tweet(Media(videos=[_video(GIF_THUMB, "gif")])))
    assert GIF_THUMB in downloaded


def test_quoted_video_thumbnail_is_downloaded(tmp_path) -> None:
    downloaded, _, _ = _run(tmp_path, _tweet(quote_media=Media(videos=[_video(QUOTED_THUMB)])))
    assert QUOTED_THUMB in downloaded


def test_thumbnails_are_not_listed_for_archivebot(tmp_path) -> None:
    _, archivebot, _ = _run(
        tmp_path,
        _tweet(Media(videos=[_video(THUMB)]), Media(videos=[_video(QUOTED_THUMB)])),
        include_video_urls=True,
    )
    assert THUMB not in archivebot and QUOTED_THUMB not in archivebot


def test_empty_thumbnail_is_skipped(tmp_path) -> None:
    downloaded, _, _ = _run(tmp_path, _tweet(Media(videos=[_video("")])))
    assert downloaded == []


def test_same_image_is_downloaded_once(tmp_path) -> None:
    photo = Photo(type="photo", url=THUMB, width=1, height=1)
    media = Media(photos=[photo], videos=[_video(THUMB)])
    downloaded, _, _ = _run(tmp_path, _tweet(media))
    assert downloaded.count(THUMB) == 1


def test_external_media_url_is_recorded_as_given(tmp_path) -> None:
    media = Media(external_raw={"type": "video", "url": YOUTUBE, "width": 1280, "height": 720})
    _, _, video_urls = _run(tmp_path, _tweet(media))
    assert YOUTUBE in video_urls
    assert video_urls.index(YOUTUBE) < video_urls.index(TWEET_URL)


def test_external_media_is_never_listed_for_archivebot(tmp_path) -> None:
    media = Media(external_raw={"url": YOUTUBE})
    _, archivebot, _ = _run(tmp_path, _tweet(media), include_video_urls=True)
    assert YOUTUBE not in archivebot


def test_quoted_external_media_is_recorded(tmp_path) -> None:
    quoted = Media(external_raw={"url": YOUTUBE})
    _, _, video_urls = _run(tmp_path, _tweet(quote_media=quoted))
    assert YOUTUBE in video_urls


def test_non_http_or_missing_external_urls_are_ignored(tmp_path) -> None:
    for external in ({"url": "javascript:alert(1)"}, {"url": None}, {"type": "video"}, {"url": ""}):
        _, _, video_urls = _run(tmp_path, _tweet(Media(external_raw=external)))
        assert video_urls == [TWEET_URL]
