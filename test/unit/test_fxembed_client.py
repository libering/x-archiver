"""Unit tests for the FxEmbed HTTP client (Task 6).

These tests lock in the transport contract of ``FxEmbedClient`` without any
real network calls: an ``httpx.MockTransport`` intercepts every request so we
can (a) assert the mandatory identifying User-Agent header is sent on each
request (R3.4), and (b) drive each FxEmbed response code through the centralized
``_raise_for_code`` handler and assert the exact fail-fast exception per the
design table (R9). The deleted cases (null tweet and ``tombstone`` placeholder)
are covered explicitly because they must win over a plain 404 not-found (R9.5).

Validates: Requirements R3.4, R9.1, R9.2, R9.3, R9.4, R9.5
"""

import httpx
import pytest

from x_archiver.backends.fxembed_client import (
    USER_AGENT,
    FxEmbedClient,
    FxEmbedResponse,
)
from x_archiver.errors import (
    ApiFailureError,
    DeletedTweetError,
    PrivateTweetError,
    TweetNotFoundError,
    UnavailableTweetError,
)


def _client_returning(payload: dict, status_code: int = 200) -> FxEmbedClient:
    """Build an FxEmbedClient whose transport always returns ``payload``.

    The handler ignores the request path so a single helper serves every code
    case; header assertions are handled separately by ``_capturing_client``.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    return FxEmbedClient(client=http_client)


def _ok_payload(tweet: dict | None = None) -> dict:
    """A minimal 200 OK envelope with a raw tweet dict."""
    return {"code": 200, "message": "OK", "tweet": tweet or {"id": "20"}}


# --- 200 OK success path (R9.1) --------------------------------------------


def test_get_status_returns_parsed_envelope_on_200() -> None:
    """A 200 OK response is parsed into an FxEmbedResponse and returned (R9.1)."""
    client = _client_returning(_ok_payload({"id": "20", "text": "hi"}))

    response = client.get_status("20")

    assert isinstance(response, FxEmbedResponse)
    assert response.code == 200
    assert response.message == "OK"
    assert response.tweet == {"id": "20", "text": "hi"}


def test_get_thread_returns_parsed_envelope_on_200() -> None:
    """The thread endpoint uses the same envelope handling as status (R9.1)."""
    client = _client_returning(_ok_payload())

    response = client.get_thread("20")

    assert response.code == 200
    assert response.tweet == {"id": "20"}


# --- Error codes map to fail-fast exceptions (R9.2 - R9.5) ------------------


def test_401_private_tweet_raises_private_error() -> None:
    """401 PRIVATE_TWEET fails fast with PrivateTweetError (R9.2)."""
    client = _client_returning(
        {"code": 401, "message": "PRIVATE_TWEET", "tweet": None},
        status_code=401,
    )

    with pytest.raises(PrivateTweetError):
        client.get_status("20")


def test_404_not_found_raises_not_found_error() -> None:
    """404 NOT_FOUND with a present tweet fails fast with TweetNotFoundError."""
    client = _client_returning(
        {"code": 404, "message": "NOT_FOUND", "tweet": {"id": "20"}},
        status_code=404,
    )

    with pytest.raises(TweetNotFoundError):
        client.get_status("20")


def test_500_api_fail_raises_api_failure_error() -> None:
    """500 API_FAIL fails fast with ApiFailureError (R9.4)."""
    client = _client_returning(
        {"code": 500, "message": "API_FAIL", "tweet": None},
        status_code=500,
    )

    with pytest.raises(ApiFailureError):
        client.get_status("20")


def test_404_with_null_tweet_raises_deleted_error() -> None:
    """404 with a null tweet is treated as deletion, not not-found (R9.5)."""
    client = _client_returning(
        {"code": 404, "message": "NOT_FOUND", "tweet": None},
        status_code=404,
    )

    with pytest.raises(DeletedTweetError):
        client.get_status("20")


def test_404_with_reasonless_tombstone_is_unavailable_not_deleted() -> None:
    """A tombstone without a ``reason`` is not assumed to be a deletion.

    Assuming deletion is what mislabelled a live private tweet as "deleted";
    without a reason the honest report is "unavailable, reason unknown".
    """
    client = _client_returning(
        {"code": 404, "message": "NOT_FOUND", "tweet": {"type": "tombstone"}},
        status_code=404,
    )

    with pytest.raises(UnavailableTweetError, match="unknown"):
        client.get_status("20")


def test_unexpected_code_raises_api_failure_error() -> None:
    """An unmapped code fails fast rather than masking the anomaly (R10.4)."""
    client = _client_returning(
        {"code": 418, "message": "TEAPOT", "tweet": None},
        status_code=418,
    )

    with pytest.raises(ApiFailureError):
        client.get_status("20")


# --- Mandatory identifying User-Agent header (R3.4) ------------------------


def test_identifying_user_agent_is_sent_on_every_request() -> None:
    """Every request carries the mandatory identifying User-Agent (R3.4)."""
    seen_user_agents: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_user_agents.append(request.headers.get("user-agent", ""))
        return httpx.Response(200, json=_ok_payload())

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    client = FxEmbedClient(client=http_client)

    client.get_status("20")
    client.get_thread("20")

    assert seen_user_agents == [USER_AGENT, USER_AGENT]


def test_default_client_uses_identifying_user_agent() -> None:
    """The default (no injected client) also sets the identifying UA (R3.4)."""
    client = FxEmbedClient()

    assert client._client.headers["user-agent"] == USER_AGENT


def test_injected_client_gets_user_agent_applied() -> None:
    """An injected client always has the mandatory UA applied (R3.4)."""
    http_client = httpx.Client(headers={"User-Agent": "something-else"})
    client = FxEmbedClient(client=http_client)

    assert client._client.headers["user-agent"] == USER_AGENT


def test_get_user_returns_raw_dict_and_sends_user_agent() -> None:
    """get_user returns the raw profile JSON and sends the identifying UA (R3.3, R3.4)."""
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["user_agent"] = request.headers.get("user-agent", "")
        captured["path"] = request.url.path
        return httpx.Response(200, json={"code": 200, "user": {"screen_name": "jack"}})

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    client = FxEmbedClient(client=http_client)

    result = client.get_user("jack")

    assert result == {"code": 200, "user": {"screen_name": "jack"}}
    assert captured["user_agent"] == USER_AGENT
    assert captured["path"] == "/jack"


# --- v2 thread endpoint correction (Task 8.1 probe finding, R3.2) ----------


def test_get_thread_v2_uses_v2_path_and_returns_raw_dict() -> None:
    """get_thread_v2 hits ``/2/thread/:id`` and returns the raw v2 envelope.

    The 8.1 probe PROVED the legacy ``/status/:id/thread`` route discards the
    self-thread array; the real container is the v2 route, whose envelope
    ``{ status, thread, author, code }`` differs from ``FxEmbedResponse`` (no
    top-level ``message``). ``map_thread`` consumes this raw dict, so the client
    returns it verbatim. The identifying User-Agent is still sent (R3.4).
    """
    captured: dict[str, str] = {}
    v2_payload = {
        "code": 200,
        "status": {"id": "20"},
        "thread": [{"id": "20"}, {"id": "21"}],
        "author": {"screen_name": "jack"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured["user_agent"] = request.headers.get("user-agent", "")
        captured["path"] = request.url.path
        return httpx.Response(200, json=v2_payload)

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    client = FxEmbedClient(client=http_client)

    result = client.get_thread_v2("20")

    assert result == v2_payload
    assert captured["path"] == "/2/thread/20"
    assert captured["user_agent"] == USER_AGENT


def test_get_thread_v2_raises_on_non_2xx() -> None:
    """A non-2xx v2 response fails fast as ApiFailureError (no masking)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"code": 500})

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(base_url=FxEmbedClient.BASE, transport=transport)
    client = FxEmbedClient(client=http_client)

    with pytest.raises(ApiFailureError):
        client.get_thread_v2("20")
