"""Video URL list writer (R1, R7.2).

Videos are recorded as URLs only — never downloaded (R7.2). This writer emits a
plain-text file listing each ``Video.url`` single direct mp4 link followed by
the originating tweet URLs, one URL per line, so a later phase (or ArchiveBot)
can fetch them without this MVP performing any video download.
"""

import os

from x_archiver.models import Video
from x_archiver.output.safety import ensure_single_line_url

VIDEO_URL_LIST_FILENAME = "video-urls.txt"


class VideoUrlListWriter:
    """Write video direct links + tweet URLs to a plain-text list (no download)."""

    def write(
        self,
        subdir: str,
        videos: list[Video],
        tweet_urls: list[str],
        external_urls: list[str] | None = None,
    ) -> str:
        """Write video, external-media and tweet URLs to ``video-urls.txt``.

        ``external_urls`` are media hosted off X (for example a YouTube embed), recorded
        exactly as the API gave them and, like videos, never fetched.


        Each ``Video.url`` is treated as a single direct link (R7.3); no
        multi-bitrate handling and no download is attempted (R7.2). Tweet URLs
        follow the video URLs so the file records both the media source and its
        context. The file is written even when empty to keep a stable artifact
        set per Target (R1.1).
        """
        # Validate before touching the disk: a bad URL must not leave a partial list.
        urls = [v.url for v in videos] + list(external_urls or []) + list(tweet_urls)
        lines = [ensure_single_line_url(url) for url in urls]
        os.makedirs(subdir, exist_ok=True)
        path = os.path.join(subdir, VIDEO_URL_LIST_FILENAME)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
            if lines:
                handle.write("\n")
        return path
