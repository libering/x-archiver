"""Example tests for FallbackBackend (R8.1, R8.2, R8.7, R8.8, R10.1)."""

import logging

import pytest

from x_archiver.backends.fallback_backend import FallbackBackend
from x_archiver.errors import ApiFailureError, UpstreamUnavailableError
from x_archiver.models import Thread, Tweet, User

LOGGER = "x_archiver.backends.fallback_backend"


def _tweet(tweet_id: str = "123") -> Tweet:
    return Tweet(
        id=tweet_id,
        url=f"https://x.com/a/status/{tweet_id}",
        text="hi",
        created_at="Mon Jan 01 00:00:00 +0000 2024",
        created_timestamp=1704067200,
        author=User(screen_name="a", name="A"),
        fetch_source="syndication",
    )


class FakePrimary:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[str] = []

    def capabilities(self) -> set:
        return set()

    def fetch_tweet(self, tweet_id: str) -> Thread:
        self.calls.append("fetch_tweet")
        assert self.error is not None
        raise self.error

    def fetch_user_profile(self, screen_name: str) -> User:
        self.calls.append("fetch_user_profile")
        assert self.error is not None
        raise self.error

    def fetch_user_timeline(self, screen_name: str, limit: int | None):
        self.calls.append("fetch_user_timeline")
        assert self.error is not None
        raise self.error


class FakeSyndication:
    def __init__(self, result: Tweet | None = None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls: list[str] = []

    def fetch_tweet(self, tweet_id: str) -> Tweet:
        self.calls.append(tweet_id)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def test_falls_back_and_logs_both_warnings(caplog: pytest.LogCaptureFixture) -> None:
    tweet = _tweet("123")
    primary = FakePrimary(UpstreamUnavailableError("HTTP 503"))
    synd = FakeSyndication(result=tweet)
    backend = FallbackBackend(primary, synd)  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        thread = backend.fetch_tweet("123")

    assert isinstance(thread, Thread)
    assert thread.root is tweet
    assert thread.tweets == []
    assert synd.calls == ["123"]
    messages = [r.getMessage() for r in caplog.records]
    assert "FxEmbed failed (HTTP 503); trying the syndication endpoint" in messages
    assert (
        "archived tweet 123 from syndication; its thread was not fetched" in messages
    )


def test_both_failures_named_in_error() -> None:
    primary = FakePrimary(UpstreamUnavailableError("HTTP 503"))
    synd = FakeSyndication(error=ApiFailureError("syndication boom"))
    backend = FallbackBackend(primary, synd)  # type: ignore[arg-type]

    with pytest.raises(ApiFailureError) as exc:
        backend.fetch_tweet("123")

    message = str(exc.value)
    assert "HTTP 503" in message
    assert "syndication boom" in message


def test_profile_and_timeline_never_use_syndication() -> None:
    primary = FakePrimary(UpstreamUnavailableError("down"))
    synd = FakeSyndication(result=_tweet())
    backend = FallbackBackend(primary, synd)  # type: ignore[arg-type]

    with pytest.raises(UpstreamUnavailableError):
        backend.fetch_user_profile("a")
    with pytest.raises(UpstreamUnavailableError):
        backend.fetch_user_timeline("a", 5)

    assert primary.calls == ["fetch_user_profile", "fetch_user_timeline"]
    assert synd.calls == []
