"""Optional inclusion of video/GIF direct URLs in the ArchiveBot list.

The ArchiveBot list normally carries tweet permalinks and image URLs only, and
video URLs are recorded separately and never fetched. Video files are large, so
putting them in the list is opt-in (``--include-video``) rather than the default.
"""

from x_archiver.archiver import Archiver, Writers
from x_archiver.cli import main
from x_archiver.models import Media, Thread, Tweet, User, Video

MP4 = "https://video.twimg.com/amplify_video/1/vid/avc1/1080x1920/x.mp4?tag=1"
GIF = "https://video.twimg.com/tweet_video/G.mp4"
QUOTED_MP4 = "https://video.twimg.com/amplify_video/2/vid/avc1/720x1280/q.mp4"


def _video(url: str, kind: str = "video") -> Video:
    return Video(type=kind, url=url, thumbnail_url="t", width=1, height=1, format="video/mp4")


def _tweet() -> Tweet:
    return Tweet(
        id="1", url="https://x.com/u/status/1", text="t", created_at="x",
        created_timestamp=1, author=User(screen_name="u", name="U"),
        media=Media(videos=[_video(MP4), _video(GIF, "gif")]),
        quote_media=Media(videos=[_video(QUOTED_MP4)]),
    )


class _Backend:
    def capabilities(self):
        return set()

    def fetch_tweet(self, tweet_id):
        return Thread(root=_tweet())


class _NoImages:
    def download(self, subdir, photos):
        return []


def _archive(tmp_path, **kwargs) -> list[str]:
    writers = Writers.default()
    writers.image_downloader = _NoImages()
    from x_archiver.target_resolver import TweetTarget

    Archiver(_Backend(), str(tmp_path), writers, **kwargs).archive_tweet(TweetTarget("1"))
    return (tmp_path / "1" / "archivebot-urls.txt").read_text(encoding="utf-8").splitlines()


def test_default_keeps_videos_out_of_the_archivebot_list(tmp_path) -> None:
    assert _archive(tmp_path) == ["https://x.com/u/status/1"]


def test_include_video_adds_every_video_and_gif_url(tmp_path) -> None:
    lines = _archive(tmp_path, include_video_urls=True)
    assert lines[0] == "https://x.com/u/status/1"  # tweet permalinks stay first
    assert set(lines[1:]) == {MP4, GIF, QUOTED_MP4}


def test_video_list_file_is_unchanged_by_the_option(tmp_path) -> None:
    _archive(tmp_path, include_video_urls=True)
    recorded = (tmp_path / "1" / "video-urls.txt").read_text(encoding="utf-8").splitlines()
    assert MP4 in recorded and GIF in recorded


def test_cli_exposes_the_flag(monkeypatch, tmp_path) -> None:
    seen = {}

    class _Spy(Archiver):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("x_archiver.cli.Archiver", _Spy)
    monkeypatch.setattr("x_archiver.cli.select_backend", lambda cookies_path=None: _Backend())
    monkeypatch.setattr(
        "x_archiver.archiver.Writers.default",
        classmethod(lambda cls: _stub_writers()),
    )
    main(["20", "-o", str(tmp_path), "--include-video"])
    assert seen.get("include_video_urls") is True


def _stub_writers():
    from x_archiver.archiver import Writers
    from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
    from x_archiver.output.json_writer import JsonWriter
    from x_archiver.output.video_url_list_writer import VideoUrlListWriter

    return Writers(JsonWriter(), _NoImages(), VideoUrlListWriter(), ArchiveBotUrlListWriter())


def test_cli_default_is_off(monkeypatch, tmp_path) -> None:
    seen = {}

    class _Spy(Archiver):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("x_archiver.cli.Archiver", _Spy)
    monkeypatch.setattr("x_archiver.cli.select_backend", lambda cookies_path=None: _Backend())
    monkeypatch.setattr(
        "x_archiver.archiver.Writers.default", classmethod(lambda cls: _stub_writers())
    )
    main(["20", "-o", str(tmp_path)])
    assert seen.get("include_video_urls", False) is False

