"""Unit tests for the security guards (path traversal + SSRF).

These lock in the defense-in-depth checks on untrusted, API-derived content:
``safe_path_component`` must refuse anything that could escape the output
directory, and ``ensure_allowed_media_url`` must refuse any non-HTTPS or
off-allow-list URL (SSRF). Both fail fast with ``UnsafeContentError``.

Validates: hardening of R1.2 (pathing) and R7.1 (image download) against
untrusted FxEmbed/twscrape response data.
"""

import pytest

from x_archiver.errors import UnsafeContentError
from x_archiver.output.safety import ensure_allowed_media_url, safe_path_component

# --- safe_path_component ----------------------------------------------------


@pytest.mark.parametrize(
    "good",
    ["20", "1600000000000000000", "jack", "Some_User", "a", "123abc"],
)
def test_safe_path_component_accepts_legit_values(good: str) -> None:
    """Legitimate tweet ids and handles pass through unchanged."""
    assert safe_path_component(good) == good


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "..",
        ".",
        "../etc",
        "a/b",
        "a\\b",
        "/abs",
        "\\server\\share",
        "C:\\Windows",
        "foo/../bar",
    ],
)
def test_safe_path_component_rejects_traversal(bad: str) -> None:
    """Separators, parent refs, absolute/drive paths and empties are refused."""
    with pytest.raises(UnsafeContentError):
        safe_path_component(bad)


# --- ensure_allowed_media_url ----------------------------------------------


@pytest.mark.parametrize(
    "good",
    [
        "https://pbs.twimg.com/media/ABC.jpg?name=orig",
        "https://video.twimg.com/ext_tw_video/1/pu/vid/720x1280/x.mp4?tag=12",
    ],
)
def test_media_url_allows_https_twimg(good: str) -> None:
    """HTTPS URLs on the X media CDNs are allowed."""
    assert ensure_allowed_media_url(good) == good


@pytest.mark.parametrize(
    "bad",
    [
        "http://pbs.twimg.com/media/ABC.jpg",            # not https
        "file:///etc/passwd",                            # local file (SSRF)
        "https://169.254.169.254/latest/meta-data/",     # cloud metadata (SSRF)
        "https://pbs.twimg.com.evil.com/x.jpg",          # suffix-spoof host
        "https://evil.com/x.jpg",                        # off allow-list
        "https://pbs.twimg.com@evil.com/x.jpg",          # userinfo trick
        "ftp://pbs.twimg.com/x.jpg",                      # wrong scheme
    ],
)
def test_media_url_rejects_ssrf_and_offlist(bad: str) -> None:
    """Non-https, metadata, spoofed-host and off-list URLs are refused."""
    with pytest.raises(UnsafeContentError):
        ensure_allowed_media_url(bad)
