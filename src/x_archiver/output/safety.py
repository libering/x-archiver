"""Security guards for untrusted content (path traversal + SSRF).

Everything the archiver writes to disk or downloads is ultimately derived from
an EXTERNAL API response (FxEmbed / twscrape), which is untrusted input. This
leaf module centralizes two defense-in-depth checks so both the pathing helper
and the image downloader share one hardened implementation (DRY):

* ``safe_path_component`` — reject any Target id / screen name / media filename
  that could escape the output directory (``..``, path separators, absolute or
  drive-qualified paths, null bytes). This backs up ``TargetResolver`` rather
  than trusting that upstream validation always ran (never trust, re-check at
  the sink).
* ``ensure_allowed_media_url`` — only allow downloading from ``https`` URLs on
  an explicit host allow-list (X''s media CDNs). This closes the SSRF hole where
  a tampered/compromised API response could point the downloader at internal
  addresses (e.g. cloud metadata), ``file://``, or arbitrary hosts.

Both fail fast with ``UnsafeContentError`` so a bad value is refused loudly, not
silently sanitized into something that still writes/fetches.
"""

import os
from urllib.parse import urlsplit

from x_archiver.errors import UnsafeContentError

# X media lives on these hosts; downloads are restricted to them over HTTPS.
# A set membership check (exact host match) avoids suffix-match bypasses like
# ``pbs.twimg.com.evil.com``.
_ALLOWED_MEDIA_HOSTS = frozenset(
    {"pbs.twimg.com", "video.twimg.com"}
)
_ALLOWED_SCHEME = "https"


def safe_path_component(component: str) -> str:
    """Return ``component`` unchanged if it is a safe single path segment.

    Rejects empty values, path separators, parent references (``..``), absolute
    or drive-qualified paths, and null bytes — any of which could redirect a
    write outside the per-target output directory. Raises ``UnsafeContentError``
    on violation (fail-fast); never silently rewrites the value.
    """
    if not component or not component.strip():
        raise UnsafeContentError("empty path component is not allowed")
    if "\x00" in component or "\0" in component:
        raise UnsafeContentError("null byte in path component is not allowed")
    if "/" in component or "\\" in component:
        raise UnsafeContentError(
            f"path separator in component is not allowed: {component!r}"
        )
    # Normalize and confirm it stays a single, non-parent segment.
    normalized = os.path.normpath(component)
    if (
        normalized in (".", "..")
        or normalized != component
        or os.path.isabs(normalized)
        or os.path.splitdrive(normalized)[0]
    ):
        raise UnsafeContentError(
            f"unsafe path component rejected: {component!r}"
        )
    return component


def ensure_allowed_media_url(url: str) -> str:
    """Return ``url`` if it is an HTTPS URL on the media host allow-list.

    Guards the downloader against SSRF: an untrusted API response must not be
    able to make the tool fetch ``file://``, an internal/metadata address, or an
    arbitrary host. Raises ``UnsafeContentError`` otherwise (fail-fast).
    """
    parts = urlsplit(url)
    if parts.scheme != _ALLOWED_SCHEME:
        raise UnsafeContentError(
            f"only https media URLs are allowed, got scheme {parts.scheme!r}"
        )
    # ``hostname`` is lower-cased and strips any userinfo/port, so the exact
    # allow-list match cannot be fooled by ``user@`` or ``:port`` tricks.
    host = parts.hostname
    if host not in _ALLOWED_MEDIA_HOSTS:
        raise UnsafeContentError(
            f"media host not on allow-list: {host!r}"
        )
    return url


def ensure_single_line_url(url: str) -> str:
    """Return ``url`` if it can be written as exactly one list line.

    The URL lists are consumed line by line (``!ao < file``), and their entries
    come from an untrusted API response. A URL containing a line break or other
    whitespace would add extra entries to the list, so it is refused. Raises
    ``UnsafeContentError`` (fail-fast) rather than silently rewriting it.
    """
    if not url or any(ch.isspace() or ord(ch) < 0x20 for ch in url):
        raise UnsafeContentError(f"URL is not safe for a one-per-line list: {url!r}")
    return url
