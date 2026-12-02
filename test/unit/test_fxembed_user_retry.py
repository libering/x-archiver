"""Profile lookups retry an intermittent 404 (observed on the live endpoint).

Live probing showed ``GET /:screen_name`` alternating between 200 and 404 for the
same existing account (e.g. 4 of 6 requests returned 404), while the tweet
endpoints stayed stable. A single 404 therefore cannot be trusted as "no such
user"; only a 404 that survives a few retries is reported.
"""

import httpx
import pytest

from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.errors import ApiFailureError

OK = {"code": 200, "message": "OK", "user": {"screen_name": "jack", "name": "jack"}}
NOT_FOUND = {"code": 404, "message": "User not found"}


def _client(responses: list[tuple[int, dict]]) -> tuple[FxEmbedClient, list[str], list[float]]:
    """Client answering from ``responses`` in order; returns it plus call/sleep logs."""
    calls: list[str] = []
    sleeps: list[float] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        status, body = queue.pop(0)
        return httpx.Response(status, json=body)

    http = httpx.Client(base_url=FxEmbedClient.BASE, transport=httpx.MockTransport(handler))
    return FxEmbedClient(client=http, sleeper=sleeps.append), calls, sleeps


def test_404_then_success_returns_the_profile() -> None:
    client, calls, _ = _client([(404, NOT_FOUND), (404, NOT_FOUND), (200, OK)])
    assert client.get_user("jack") == OK
    assert len(calls) == 3


def test_persistent_404_reports_after_bounded_retries() -> None:
    client, calls, _ = _client([(404, NOT_FOUND)] * 10)
    with pytest.raises(ApiFailureError, match="not found after"):
        client.get_user("jack")
    assert len(calls) == 4  # first try plus three retries


def test_retries_wait_between_attempts() -> None:
    client, _, sleeps = _client([(404, NOT_FOUND), (200, OK)])
    client.get_user("jack")
    assert len(sleeps) == 1 and sleeps[0] > 0


def test_success_on_first_try_does_not_sleep_or_retry() -> None:
    client, calls, sleeps = _client([(200, OK)])
    client.get_user("jack")
    assert len(calls) == 1 and sleeps == []


def test_server_error_is_not_retried() -> None:
    client, calls, _ = _client([(500, {"code": 500, "message": "API_FAIL"})])
    with pytest.raises(ApiFailureError):
        client.get_user("jack")
    assert len(calls) == 1
