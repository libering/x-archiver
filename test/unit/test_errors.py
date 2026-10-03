"""Unit tests for the exception hierarchy (Task 3).

These tests lock in the fail-fast contract: every archiver error subclasses
``ArchiverError`` (so callers can catch the whole family with one handler),
each subclass is a distinct type (so orchestration can log a tailored reason
per failure mode), and each remains a plain ``Exception`` that carries a
message. This mirrors the design's "Error Handling" section one-to-one.

Validates: Requirements R2.3, R4.1, R5.3, R9.2, R9.3, R9.4, R9.5, R10.4
"""

import pytest

from x_archiver.errors import (
    ApiFailureError,
    ArchiverError,
    CapabilityError,
    DeletedTweetError,
    MissingCookieError,
    PrivateTweetError,
    TweetNotFoundError,
    UnsupportedInputError,
)

# Every concrete error defined by the design, excluding the base itself.
SUBCLASSES = [
    UnsupportedInputError,
    PrivateTweetError,
    TweetNotFoundError,
    DeletedTweetError,
    ApiFailureError,
    MissingCookieError,
    CapabilityError,
]


def test_base_is_an_exception() -> None:
    """ArchiverError must be a real Exception, catchable by callers."""
    assert issubclass(ArchiverError, Exception)


@pytest.mark.parametrize("error_type", SUBCLASSES)
def test_every_error_subclasses_archiver_error(error_type: type) -> None:
    """All archiver errors share the ArchiverError base (single catch point)."""
    assert issubclass(error_type, ArchiverError)


@pytest.mark.parametrize("error_type", SUBCLASSES)
def test_instance_is_catchable_as_archiver_error(error_type: type) -> None:
    """A raised subclass is caught by ``except ArchiverError`` (fail-fast)."""
    with pytest.raises(ArchiverError):
        raise error_type("boom")


@pytest.mark.parametrize("error_type", SUBCLASSES)
def test_error_carries_its_message(error_type: type) -> None:
    """Each error preserves a loggable reason string (R10.1 fail-fast logging)."""
    reason = "specific failure reason"
    err = error_type(reason)

    assert str(err) == reason


def test_subclasses_are_distinct_types() -> None:
    """Distinct types let orchestration discriminate the exact failure mode."""
    assert len(set(SUBCLASSES)) == len(SUBCLASSES)
    # A sibling is not accidentally a subclass of another sibling.
    assert not issubclass(PrivateTweetError, TweetNotFoundError)
    assert not issubclass(DeletedTweetError, TweetNotFoundError)


def test_base_error_is_not_caught_as_a_subclass() -> None:
    """The base ArchiverError is not itself one of the specific failures."""
    with pytest.raises(ArchiverError) as excinfo:
        raise ArchiverError("generic")

    assert not isinstance(excinfo.value, tuple(SUBCLASSES))
