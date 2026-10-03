"""Abstract Backend interface and capability declarations (R11.1).

This is the single fetch interface both concrete backends implement, so the
orchestrator and output writers depend on one stable contract rather than on a
specific fetch implementation (R11.1, R11.3). Per the interface-first rule
(R8.4) it is defined before either concrete backend.

Each backend advertises what it can do via ``capabilities()`` so the caller can
gate requests instead of relying on exceptions alone: the login-free FxEmbed
backend exposes ``{TWEET, USER_PROFILE}`` and its ``fetch_user_timeline`` raises
``CapabilityError``; the enhanced twscrape backend exposes ``{USER_TIMELINE}``.
The methods stay abstract here — mapping and HTTP concerns belong to the
concrete backends, keeping this module a pure boundary.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from enum import Enum, auto

from x_archiver.models import Thread, Tweet, User


class Capability(Enum):
    """A fetch operation a backend can perform.

    Used as a set per backend so the orchestrator can check support up front
    (R11.1). ``auto()`` values are opaque identifiers; only membership matters.
    """

    TWEET = auto()  # fetch single tweet + self-thread
    USER_PROFILE = auto()
    USER_TIMELINE = auto()


class Backend(ABC):
    """Abstract fetch interface implemented by every backend (R11.1).

    Concrete backends map their source responses onto the shared data models
    (``Thread`` / ``User`` / ``Tweet``) so downstream writers never depend on a
    backend-specific shape (R11.3).
    """

    @abstractmethod
    def capabilities(self) -> set[Capability]:
        """Return the set of operations this backend supports (R11.1)."""

    @abstractmethod
    def fetch_tweet(self, tweet_id: str) -> Thread:
        """Fetch a tweet and its author self-thread (R3.1, R3.2)."""

    @abstractmethod
    def fetch_user_profile(self, screen_name: str) -> User:
        """Fetch a user profile (R3.3)."""

    @abstractmethod
    def fetch_user_timeline(
        self, screen_name: str, limit: int | None
    ) -> Iterator[Tweet]:
        """Yield timeline tweets. FxEmbedBackend raises CapabilityError (R4.1)."""
