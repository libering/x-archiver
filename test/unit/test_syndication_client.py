"""Example tests for SyndicationClient (R8.3, R8.7) over httpx.MockTransport."""

import json
from pathlib import Path

import httpx
import pytest

from x_archiver.backends.fxembed_client import USER_AGENT
from x_archiver.backends.syndication_client import (
    SYNDICATION_URL,
    SyndicationClient,
    syndication_token,
)
from x_archiver.errors import ApiFailureError
from x_archiver.models import Tweet

SAMPLE = Path(__file__).resolve().parents[1] / "spike-samples" / "syndication-photos.json"


def _client(handler) -> SyndicationClient:
    return SyndicationClient(httpx.Client(transport=httpx.MockTransport(handler)))


def test_request_params_and_user_agent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=SAMPLE.read_bytes())

    tweet_id = json.loads(SAMPLE.read_text(encoding="utf-8"))["id_str"]
    _client(handler).fetch_tweet(tweet_id)

    assert len(seen) == 1
    request = seen[0]
    assert str(request.url).startswith(SYNDICATION_URL)
    assert request.url.params["id"] == tweet_id
    assert request.url.params["token"] == syndication_token(tweet_id)
    assert request.headers["User-Agent"] == USER_AGENT


def test_success_returns_syndication_tweet() -> None:
    payload = json.loads(SAMPLE.read_text(encoding="utf-8"))
    client = _client(lambda request: httpx.Response(200, json=payload))

    tweet = client.fetch_tweet(payload["id_str"])

    assert isinstance(tweet, Tweet)
    assert tweet.id == payload["id_str"]
    assert tweet.fetch_source == "syndication"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, content=b"<html><body>Not Found</body></html>"),
        httpx.Response(200, content=b""),
        httpx.Response(200, json={"__typename": "TweetTombstone", "tombstone": {}}),
    ],
    ids=["404-html", "empty-body", "tombstone"],
)
def test_failures_raise_api_failure_error(response: httpx.Response) -> None:
    client = _client(lambda request: response)

    with pytest.raises(ApiFailureError):
        client.fetch_tweet("2120954896363200630")
