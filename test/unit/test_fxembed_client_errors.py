"""Error mapping for the v2 thread route and FxEmbed unavailability.

``fetch_tweet`` uses ``/2/thread/:id``. Its failure modes must surface as the
project's own exception types (R9), and a service that is down, slow or returns
non-JSON must fail fast with a clear ``FxEmbed unavailable`` message instead of
leaking a raw httpx/JSON traceback. Response bodies below mirror live probes of
the v2 route (404 -> ``{"status": null, "thread": null, "author": null}``).

Validates: Requirements R9.1-R9.5, R10.1
"""

import httpx
import pytest

from x_archiver.backends.fxembed_client import FxEmbedClient
from x_archiver.errors import (
    ApiFailureError,
    DeletedTweetError,
    PrivateTweetError,
    TweetNotFoundError,
)


def _client(handler) -> FxEmbedClient:
    transport = httpx.MockTransport(handler)
    return FxEmbedClient(
        client=httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    )


def _returning(status: int, body: dict) -> FxEmbedClient:
    return _client(lambda request: httpx.Response(status, json=body))


def test_v2_404_with_null_status_is_deleted() -> None:
    client = _returning(
        404, {"status": None, "thread": None, "author": None, "code": 404}
    )
    with pytest.raises(DeletedTweetError):
        client.get_thread_v2("20")


def test_v2_404_with_message_is_not_found() -> None:
    client = _returning(404, {"code": 404, "message": "NOT_FOUND", "status": {"x": 1}})
    with pytest.raises(TweetNotFoundError):
        client.get_thread_v2("20")


def test_v2_401_is_private() -> None:
    client = _returning(401, {"code": 401, "message": "PRIVATE_TWEET"})
    with pytest.raises(PrivateTweetError):
        client.get_thread_v2("20")


def test_v2_500_is_api_failure() -> None:
    client = _returning(500, {"code": 500, "message": "API_FAIL"})
    with pytest.raises(ApiFailureError):
        client.get_thread_v2("20")


def test_v2_400_is_api_failure_not_a_raw_httpx_error() -> None:
    client = _returning(
        400, {"code": 400, "message": "id: tweet ID must be a numeric snowflake"}
    )
    with pytest.raises(ApiFailureError):
        client.get_thread_v2("abc")


@pytest.mark.parametrize("method", ["get_status", "get_thread_v2", "get_user"])
def test_non_json_body_is_reported_as_unavailable(method: str) -> None:
    client = _client(lambda request: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(ApiFailureError, match="FxEmbed unavailable"):
        getattr(client, method)("20")


@pytest.mark.parametrize("method", ["get_status", "get_thread_v2", "get_user"])
@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")],
    ids=["connect-error", "timeout"],
)
def test_network_failure_is_reported_as_unavailable(
    method: str, error: Exception
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(ApiFailureError, match="FxEmbed unavailable"):
        getattr(_client(handler), method)("20")


def test_user_endpoint_non_2xx_is_api_failure() -> None:
    client = _returning(500, {"code": 500})
    with pytest.raises(ApiFailureError):
        client.get_user("jack")
