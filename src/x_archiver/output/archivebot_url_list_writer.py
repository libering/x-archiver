"""ArchiveBot URL list writer (R1.1).

Emits a plain-text file with one URL per line, suitable for feeding to
ArchiveBot via ``!ao < file``. Keeping the format to a bare, newline-delimited
URL list (no headers, no commentary) is what makes it directly consumable.
"""

import os

from x_archiver.output.safety import ensure_single_line_url

ARCHIVEBOT_URL_LIST_FILENAME = "archivebot-urls.txt"


class ArchiveBotUrlListWriter:
    """Write a plain-text, one-URL-per-line list feedable to ``!ao < file``."""

    def write(self, subdir: str, urls: list[str]) -> str:
        """Write ``urls`` (one per line) to ``archivebot-urls.txt``; return path.

        A trailing newline is added when the list is non-empty so the file is
        POSIX-clean and ``!ao < file`` reads the final URL. The file is created
        even for an empty list to keep the four-artifact set stable per Target.
        """
        # Validate before touching the disk: a bad URL must not leave a partial list.
        urls = [ensure_single_line_url(url) for url in urls]
        os.makedirs(subdir, exist_ok=True)
        path = os.path.join(subdir, ARCHIVEBOT_URL_LIST_FILENAME)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(urls))
            if urls:
                handle.write("\n")
        return path
