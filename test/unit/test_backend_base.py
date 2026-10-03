"""Unit tests for the abstract Backend interface (Task 4).

These tests lock in the pluggable-backend contract: the abstract ``Backend``
cannot be instantiated directly (so every backend must supply all four fetch
operations), while a minimal concrete subclass that implements them all can be
instantiated and satisfies the interface. The ``Capability`` enum members are
also asserted to exist as distinct values, since backends advertise support as
a set of these members.

Validates: Requirements R11.1
"""

from collections.abc import Iterator

import pytest

from x_archiver.backends.base import Backend, Capability
from x_archiver.models import Thread, Tweet, User


def _make_tweet(tweet_id: str = "1") -> Tweet:
    """Build a minimal valid Tweet for use in the fake backend's returns."""
    author = User(screen_name="tester", name="Tester")
    return Tweet(
        id=tweet_id,
        url=f"https://x.com/tester/status/{tweet_id}",
        text="hello",
        created_at="2026-01-01T00:00:00Z",
        created_timestamp=1767225600,
        author=author,
    )


class FakeBackend(Backend):
    """Minimal concrete backend implementing every abstract method."""

    def capabilities(self) -> set[Capability]:
        return {Capability.TWEET, Capability.USER_PROFILE}

    def fetch_tweet(self, tweet_id: str) -> Thread:
        return Thread(root=_make_tweet(tweet_id))

    def fetch_user_profile(self, screen_name: str) -> User:
        return User(screen_name=screen_name, name=screen_name)

    def fetch_user_timeline(
        self, screen_name: str, limit: int | None
    ) -> Iterator[Tweet]:
        yield _make_tweet()


def test_capability_has_three_distinct_members() -> None:
    """The three declared capabilities exist and are distinct."""
    members = {Capability.TWEET, Capability.USER_PROFILE, Capability.USER_TIMELINE}

    assert len(members) == 3


def test_backend_abc_cannot_be_instantiated() -> None:
    """The abstract Backend must not be constructible on its own (R11.1)."""
    with pytest.raises(TypeError):
        Backend()  # type: ignore[abstract]


def test_incomplete_subclass_cannot_be_instantiated() -> None:
    """A subclass missing an abstract method stays abstract (R11.1)."""

    class Partial(Backend):
        def capabilities(self) -> set[Capability]:
            return set()

    with pytest.raises(TypeError):
        Partial()  # type: ignore[abstract]


def test_complete_subclass_satisfies_the_interface() -> None:
    """A subclass implementing all methods instantiates and behaves (R11.1)."""
    backend = FakeBackend()

    assert isinstance(backend, Backend)
    assert backend.capabilities() == {Capability.TWEET, Capability.USER_PROFILE}

    thread = backend.fetch_tweet("42")
    assert isinstance(thread, Thread)
    assert thread.root.id == "42"

    user = backend.fetch_user_profile("someone")
    assert isinstance(user, User)
    assert user.screen_name == "someone"

    timeline = backend.fetch_user_timeline("someone", limit=None)
    first = next(iter(timeline))
    assert isinstance(first, Tweet)
