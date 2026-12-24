"""A tombstone's ``reason`` decides the error the user sees.

Found live: a tweet from a protected account returned HTTP 404 with
``status: {"type": "tombstone", "reason": "private", ...}``, and the tool reported
it as "deleted or does not exist". The body below is that live response.
"""

import httpx
import pytest

from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.errors import (
    ArchiverError,
    DeletedTweetError,
    PrivateTweetError,
    UnavailableTweetError,
)

LIVE_PRIVATE = {
    "status": {
        "type": "tombstone",
        "provider": "twitter",
        "reason": "private",
        "message": "This post is from a private account",
        "id": "2125605249851490580",
        "url": "https://x.com/i/status/2125605249851490580",
    },
    "thread": None,
    "author": None,
    "code": 404,
}


def _tombstone(reason: str, message: str = "m") -> dict:
    return {"type": "tombstone", "reason": reason, "message": message, "id": "1"}


def _client(status: int, body: dict) -> FxEmbedClient:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    return FxEmbedClient(client=httpx.Client(base_url=FxEmbedClient.BASE, transport=transport))


def test_live_private_tombstone_is_reported_as_private() -> None:
    with pytest.raises(PrivateTweetError, match="private"):
        _client(404, LIVE_PRIVATE).get_thread_v2("2125605249851490580")


@pytest.mark.parametrize(
    ("reason", "error"),
    [
        ("private", PrivateTweetError),
        ("deleted", DeletedTweetError),
        ("suspended", UnavailableTweetError),
        ("unavailable", UnavailableTweetError),
        ("something-new", UnavailableTweetError),
    ],
)
def test_reason_maps_to_the_matching_error(reason: str, error: type) -> None:
    body = {"status": _tombstone(reason), "thread": None, "author": None, "code": 404}
    with pytest.raises(error):
        _client(404, body).get_thread_v2("1")


def test_message_names_the_reason_and_keeps_the_api_text() -> None:
    body = {"status": _tombstone("suspended", "Account suspended"), "code": 404}
    with pytest.raises(UnavailableTweetError) as caught:
        _client(404, body).get_thread_v2("1")
    assert "suspended" in str(caught.value) and "Account suspended" in str(caught.value)


def test_tombstone_wins_even_when_the_code_is_200() -> None:
    body = {"status": _tombstone("suspended"), "thread": [], "author": None, "code": 200}
    with pytest.raises(UnavailableTweetError):
        _client(200, body).get_thread_v2("1")


def test_legacy_route_tombstone_uses_its_reason_too() -> None:
    body = {"code": 404, "message": "NOT_FOUND", "status": _tombstone("private")}
    with pytest.raises(PrivateTweetError):
        _client(404, body).get_thread_v2("1")


def test_null_status_is_still_deleted_or_missing() -> None:
    body = {"status": None, "thread": None, "author": None, "code": 404}
    with pytest.raises(DeletedTweetError, match="does not exist"):
        _client(404, body).get_thread_v2("1")


def test_unavailable_is_an_archiver_error() -> None:
    assert issubclass(UnavailableTweetError, ArchiverError)
