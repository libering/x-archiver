"""FxEmbedClient: failure classes, 429 backoff and the timeline route.

Validates: Requirements 3.1, 3.2, 5.3, 5.4, 5.6, 8.1
"""

import httpx
import pytest

from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.errors import (
    ApiFailureError,
    RateLimitedError,
    UpstreamUnavailableError,
)

OK = {"code": 200, "message": "OK", "results": []}
NOT_FOUND = {"code": 404, "message": "NOT_FOUND"}


def _make(handler) -> tuple[FxEmbedClient, list[float], list[httpx.Request]]:
    sleeps: list[float] = []
    requests: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    http = httpx.Client(
        base_url=FxEmbedClient.BASE, transport=httpx.MockTransport(recording)
    )
    return FxEmbedClient(client=http, sleeper=sleeps.append), sleeps, requests


def _sequence(*responses):
    """Handler that answers with each response in order (last one repeats)."""
    items = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        return items.pop(0) if len(items) > 1 else items[0]

    return handler


def test_429_then_200_succeeds_with_exponential_sleeps() -> None:
    client, sleeps, requests = _make(
        _sequence(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, json={"code": 200, "message": "OK", "status": {}}),
        )
    )
    assert client.get_thread_v2("20")["code"] == 200
    assert sleeps == [2.0, 4.0]
    assert len(requests) == 3


def test_429_four_times_raises_rate_limited() -> None:
    client, sleeps, requests = _make(_sequence(httpx.Response(429)))
    with pytest.raises(RateLimitedError):
        client.get_thread_v2("20")
    assert sleeps == [2.0, 4.0, 8.0]
    assert len(requests) == 4


def test_http_502_is_upstream_unavailable() -> None:
    client, _, _ = _make(_sequence(httpx.Response(502, text="bad gateway")))
    with pytest.raises(UpstreamUnavailableError):
        client.get_thread_v2("20")


def test_connection_error_is_upstream_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client, _, _ = _make(handler)
    with pytest.raises(UpstreamUnavailableError):
        client.get_thread_v2("20")


def test_html_body_is_upstream_unavailable() -> None:
    client, _, _ = _make(_sequence(httpx.Response(200, text="<html>x</html>")))
    with pytest.raises(UpstreamUnavailableError):
        client.get_thread_v2("20")


def test_body_code_500_is_upstream_unavailable_and_api_failure() -> None:
    client, _, _ = _make(
        _sequence(httpx.Response(200, json={"code": 500, "message": "API_FAIL"}))
    )
    with pytest.raises(UpstreamUnavailableError) as info:
        client.get_thread_v2("20")
    assert isinstance(info.value, ApiFailureError)


def test_profile_statuses_first_page_404_twice_then_200() -> None:
    client, sleeps, requests = _make(
        _sequence(
            httpx.Response(200, json=NOT_FOUND),
            httpx.Response(200, json=NOT_FOUND),
            httpx.Response(200, json=OK),
        )
    )
    assert client.get_profile_statuses("jack", None, False)["code"] == 200
    assert len(requests) == 3
    assert sleeps == [1.5, 3.0]


def test_profile_statuses_404_four_times_raises_naming_handle() -> None:
    client, _, requests = _make(_sequence(httpx.Response(404, json=NOT_FOUND)))
    with pytest.raises(ApiFailureError, match="jack"):
        client.get_profile_statuses("jack", None, False)
    assert len(requests) == 4


def test_later_page_404_is_retried_too() -> None:
    """Seen live: a later page answered 404 once, then 200 on retry."""
    client, sleeps, requests = _make(
        _sequence(httpx.Response(404, json=NOT_FOUND), httpx.Response(200, json=OK))
    )
    client.get_profile_statuses("jack", "CUR", False)
    assert len(requests) == 2
    assert len(sleeps) == 1


@pytest.mark.parametrize(
    ("cursor", "with_replies", "expected"),
    [
        (None, False, {}),
        (None, True, {"with_replies": "true"}),
        ("abc", False, {"cursor": "abc"}),
        ("abc", True, {"cursor": "abc", "with_replies": "true"}),
    ],
)
def test_query_params(cursor, with_replies, expected) -> None:
    client, _, requests = _make(_sequence(httpx.Response(200, json=OK)))
    client.get_profile_statuses("jack", cursor, with_replies)
    request = requests[0]
    assert request.url.path == "/2/profile/jack/statuses"
    assert dict(request.url.params) == expected
