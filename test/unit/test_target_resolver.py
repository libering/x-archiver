"""Unit tests for the target resolver (Task 5).

These tests lock in the R2 normalization contract: every supported input form
(x.com/twitter.com URLs, a raw numeric tweet id, an ``@handle``, and a bare
handle) resolves to the correct frozen ``Target``, and every unsupported form
fails fast with ``UnsupportedInputError`` (R2.3). They also confirm the
resolved Targets are immutable, hashable values so the rest of the pipeline can
treat a Target as a stable key.

Validates: Requirements R2.1, R2.2, R2.3
"""

import pytest

from x_archiver.errors import UnsupportedInputError
from x_archiver.target_resolver import (
    TargetResolver,
    TweetTarget,
    UserTarget,
)


@pytest.fixture
def resolver() -> TargetResolver:
    """A stateless resolver reused across cases."""
    return TargetResolver()


# --- Tweet targets (R2.1) --------------------------------------------------

TWEET_INPUTS = [
    ("https://x.com/jack/status/20", "20"),
    ("https://twitter.com/jack/status/20", "20"),
    ("http://x.com/Some_User/status/1234567890123456789", "1234567890123456789"),
    ("x.com/nasa/status/42?s=20&t=abc", "42"),  # query suffix ignored
    ("https://x.com/nasa/status/42#anchor", "42"),  # fragment ignored
    ("/nasa/status/99", "99"),  # bare path form
    ("1234567890", "1234567890"),  # raw numeric id
]


@pytest.mark.parametrize("raw_input, expected_id", TWEET_INPUTS)
def test_resolves_tweet_targets(
    resolver: TargetResolver, raw_input: str, expected_id: str
) -> None:
    """URLs and raw ids normalize to a TweetTarget carrying the id (R2.1)."""
    target = resolver.resolve(raw_input)

    assert target == TweetTarget(tweet_id=expected_id)


def test_status_url_wins_over_handle(resolver: TargetResolver) -> None:
    """A ``/status/<id>`` URL resolves to the tweet, not the handle segment."""
    target = resolver.resolve("https://x.com/jack/status/20")

    assert isinstance(target, TweetTarget)


# --- User targets (R2.2) ---------------------------------------------------

USER_INPUTS = [
    ("@jack", "jack"),
    ("jack", "jack"),
    ("@Some_User", "Some_User"),
    ("a", "a"),  # 1-char handle boundary
    ("abcdefghijklmno", "abcdefghijklmno"),  # 15-char handle boundary
    ("123abc", "123abc"),  # digits allowed inside a handle
]


@pytest.mark.parametrize("raw_input, expected_name", USER_INPUTS)
def test_resolves_user_targets(
    resolver: TargetResolver, raw_input: str, expected_name: str
) -> None:
    """``@handle`` and bare handles normalize to a UserTarget (R2.2)."""
    target = resolver.resolve(raw_input)

    assert target == UserTarget(screen_name=expected_name)


def test_leading_and_trailing_whitespace_is_trimmed(
    resolver: TargetResolver,
) -> None:
    """Surrounding whitespace does not change the resolved target."""
    assert resolver.resolve("  @jack  ") == UserTarget(screen_name="jack")
    assert resolver.resolve("  20  ") == TweetTarget(tweet_id="20")


# --- Unsupported input (R2.3) ----------------------------------------------

UNSUPPORTED_INPUTS = [
    "",  # empty
    "   ",  # whitespace only
    "this handle is way too long to be valid",  # spaces + > 15 chars
    "toolonghandle16x",  # 16 chars, exceeds the handle limit
    "bad!name",  # illegal punctuation
    "@bad!name",  # illegal punctuation after @
    "https://example.com/not/a/tweet",  # no /status/<id> segment
    "@",  # @ with no handle
    "user@host",  # embedded @, not a leading one
]


@pytest.mark.parametrize("raw_input", UNSUPPORTED_INPUTS)
def test_unsupported_input_fails_fast(
    resolver: TargetResolver, raw_input: str
) -> None:
    """No supported shape raises UnsupportedInputError (R2.3)."""
    with pytest.raises(UnsupportedInputError):
        resolver.resolve(raw_input)


def test_unsupported_error_names_the_input(resolver: TargetResolver) -> None:
    """The failure reason identifies the offending input (R2.3)."""
    with pytest.raises(UnsupportedInputError) as excinfo:
        resolver.resolve("bad!name")

    assert "bad!name" in str(excinfo.value)


# --- Value-type guarantees -------------------------------------------------


def test_targets_are_frozen(resolver: TargetResolver) -> None:
    """Resolved targets are immutable frozen dataclasses."""
    tweet = resolver.resolve("20")
    user = resolver.resolve("@jack")

    with pytest.raises(AttributeError):
        tweet.tweet_id = "99"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        user.screen_name = "other"  # type: ignore[misc]


def test_targets_are_hashable(resolver: TargetResolver) -> None:
    """Frozen targets can be used as dict keys / set members."""
    targets = {resolver.resolve("20"), resolver.resolve("@jack")}

    assert TweetTarget(tweet_id="20") in targets
    assert UserTarget(screen_name="jack") in targets
