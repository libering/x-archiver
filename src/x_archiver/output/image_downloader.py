"""Original-resolution image downloader (R1, R7.1).

Downloads each photo using the returned ``url`` verbatim. FxEmbed already puts
``?name=orig`` on the photo URL, so the downloader must never re-append
``:orig`` or ``?name=orig`` (R7.1) — doing so would corrupt the request. The
saved filename is derived from the media basename in the URL path (e.g.
``.../media/DHEXH7RV0AAUwKj.jpg?name=orig`` -> ``DHEXH7RV0AAUwKj.jpg``). The
pbs.twimg.com media basename is globally unique, so a numeric index prefix is
added ONLY when two basenames collide within one download batch.

The httpx client is injectable so tests can drive an ``httpx.MockTransport``
with no real network access.
"""

import os
from urllib.parse import urlsplit

import httpx

from x_archiver.models import Photo
from x_archiver.output.safety import ensure_allowed_media_url, safe_path_component


class ImageDownloader:
    """Download tweet photos at original resolution into a subdirectory."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        """Store an injectable httpx client (default created lazily on use).

        Tests pass a client backed by ``httpx.MockTransport`` so no real
        network call is made; production uses a plain client with a timeout.
        """
        self._client = client or httpx.Client(timeout=60.0)

    def download(self, subdir: str, photos: list[Photo]) -> list[str]:
        """Download each ``photo.url`` as-is and return the written paths (R7.1).

        The URL is used verbatim (already ``?name=orig``); filenames come from
        the URL basename with a numeric index prefix only on collision.
        """
        os.makedirs(subdir, exist_ok=True)
        filenames = _resolve_filenames([photo.url for photo in photos])
        written: list[str] = []
        for photo, filename in zip(photos, filenames, strict=True):
            # SSRF guard: the URL comes from an untrusted API response, so only
            # allow HTTPS fetches from X's media CDNs (fail-fast otherwise).
            safe_url = ensure_allowed_media_url(photo.url)
            # Path-traversal guard: the filename is derived from that same
            # untrusted URL, so re-validate it is a single safe segment.
            path = os.path.join(subdir, safe_path_component(filename))
            # Use the URL exactly as returned by FxEmbed; never re-append
            # ``:orig`` or ``?name=orig`` (R7.1).
            response = self._client.get(safe_url)
            response.raise_for_status()
            with open(path, "wb") as handle:
                handle.write(response.content)
            written.append(path)
        return written


def _media_basename(url: str) -> str:
    """Extract the media basename from a photo URL path, ignoring the query.

    ``.../media/DHEXH7RV0AAUwKj.jpg?name=orig`` -> ``DHEXH7RV0AAUwKj.jpg``.
    The query string is dropped by parsing only the URL path component, so the
    ``?name=orig`` marker never leaks into the saved filename.
    """
    path = urlsplit(url).path
    return os.path.basename(path)


def _resolve_filenames(urls: list[str]) -> list[str]:
    """Map URLs to unique filenames, prefixing an index only on collision.

    The pbs.twimg.com basename is normally globally unique, so most batches
    keep the bare basename. When two URLs yield the same basename, every member
    of that colliding group gets a ``<index>_`` prefix to disambiguate while
    keeping the original name recognizable.
    """
    basenames = [_media_basename(url) for url in urls]
    counts: dict[str, int] = {}
    for name in basenames:
        counts[name] = counts.get(name, 0) + 1

    filenames: list[str] = []
    for index, name in enumerate(basenames):
        if counts[name] > 1:
            filenames.append(f"{index}_{name}")
        else:
            filenames.append(name)
    return filenames
