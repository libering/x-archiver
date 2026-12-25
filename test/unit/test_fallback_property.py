"""Property test: the syndication fallback runs exactly for Fallback_Triggers.

Validates: Requirements 8.1, 8.2, 8.6
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.fallback_backend import FallbackBackend
from x_archiver.errors import (
    ApiFailureError,
    CapabilityError,
    DeletedTweetError,
    MissingCookieError,
    PrivateTweetError,
    RateLimitedError,
    TweetNotFoundError,
    UnavailableTweetError,
    UnsafeContentError,
    UnsupportedInputError,
    UpstreamUnavailableError,
)
from x_archiver.models import Thread, Tweet, User

TRIGGERS = [UpstreamUnavailableError, RateLimitedError]
NON_TRIGGERS = [
    ApiFailureError,  # the plain parent: a definitive API failure, not a trigger
    PrivateTweetError,
    TweetNotFoundError,
    DeletedTweetError,
    UnavailableTweetError,
    CapabilityError,
    MissingCookieError,
    UnsafeContentError,
    UnsupportedInputError,
    RuntimeError,
]


def _tweet(tweet_id: str) -> Tweet:
    return Tweet(
        id=tweet_id,
        url=f"https://x.com/u/status/{tweet_id}",
        text="t",
        created_at="x",
        created_timestamp=1,
        author=User(screen_name="u", name="U"),
    )


class _RaisingPrimary:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def fetch_tweet(self, tweet_id: str) -> Thread:
        raise self._error


class _CountingSyndication:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch_tweet(self, tweet_id: str) -> Tweet:
        self.calls.append(tweet_id)
        return _tweet(tweet_id)


_ids = st.text(alphabet="0123456789", min_size=1, max_size=19)
_messages = st.text(max_size=30)


# Feature: login-free-timeline, Property 4: Fallback runs exactly for Fallback_Triggers
@settings(max_examples=100, deadline=None)
@given(error_type=st.sampled_from(TRIGGERS), message=_messages, tweet_id=_ids)
def test_fallback_runs_for_every_trigger(error_type, message, tweet_id) -> None:
    syndication = _CountingSyndication()
    backend = FallbackBackend(
        _RaisingPrimary(error_type(message)),  # type: ignore[arg-type]
        syndication,  # type: ignore[arg-type]
    )

    thread = backend.fetch_tweet(tweet_id)

    assert syndication.calls == [tweet_id]
    assert thread.root.id == tweet_id


# Feature: login-free-timeline, Property 4: Fallback runs exactly for Fallback_Triggers
@settings(max_examples=100, deadline=None)
@given(error_type=st.sampled_from(NON_TRIGGERS), message=_messages, tweet_id=_ids)
def test_non_triggers_propagate_unchanged_without_fallback(
    error_type, message, tweet_id
) -> None:
    error = error_type(message)
    syndication = _CountingSyndication()
    backend = FallbackBackend(
        _RaisingPrimary(error),  # type: ignore[arg-type]
        syndication,  # type: ignore[arg-type]
    )

    try:
        backend.fetch_tweet(tweet_id)
    except BaseException as raised:  # noqa: BLE001 - identity is what we assert
        assert raised is error
    else:  # pragma: no cover
        raise AssertionError("expected the primary's error to propagate")

    assert syndication.calls == []
