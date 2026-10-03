"""Unit tests for the ``FxEmbedBackend`` login-free backend (Task 9).

These tests exercise the backend's wiring of the transport client to the schema
mappers with a *mocked* ``FxEmbedClient`` — no network calls. They lock in:

- ``capabilities()`` is exactly ``{TWEET, USER_PROFILE}`` (no ``USER_TIMELINE``)
  (R11.1).
- ``fetch_tweet`` uses the v2 thread route + ``map_thread`` to return a
  ``Thread`` whose ``root`` is the subject tweet and whose ``tweets`` hold the
  additional self-thread tweets (R3.1, R3.2).
- ``fetch_user_profile`` maps the ``/:screen_name`` profile envelope onto a
  ``User`` via ``map_api_user`` (R3.3), validated against the real captured
  ``user-profile.json`` fixture.
- ``fetch_user_timeline`` fails fast with ``CapabilityError`` (R4.1).

Validates: Requirements R3.1, R3.2, R3.3, R4.1, R11.1
"""

import json
from pathlib import Path

import pytest

from x_archiver.backends.base import Backend, Capability
from x_archiver.backends.fxembed_backend import FxEmbedBackend, map_api_user
from x_archiver.errors import CapabilityError
from x_archiver.models import Thread, User

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "spike-samples"


def _load_fixture(name: str) -> dict:
    """Load a captured spike fixture as a dict."""
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


class _FakeClient:
    """A minimal stand-in for ``FxEmbedClient`` (no network).

    Records the arguments each method receives and returns the pre-seeded
    payloads, so tests assert both the returned mapping and the routing (which
    client method the backend called with which id).
    """

    def __init__(
        self, thread_v2: dict | None = None, user: dict | None = None
    ) -> None:
        self._thread_v2 = thread_v2
        self._user = user
        self.thread_v2_calls: list[str] = []
        self.user_calls: list[str] = []

    def get_thread_v2(self, tweet_id: str) -> dict:
        self.thread_v2_calls.append(tweet_id)
        assert self._thread_v2 is not None, "thread_v2 payload not seeded"
        return self._thread_v2

    def get_user(self, screen_name: str) -> dict:
        self.user_calls.append(screen_name)
        assert self._user is not None, "user payload not seeded"
        return self._user


# --- capabilities (R11.1) ---------------------------------------------------


def test_backend_is_a_backend_subclass() -> None:
    """FxEmbedBackend satisfies the abstract Backend interface (R11.1)."""
    assert issubclass(FxEmbedBackend, Backend)
    assert isinstance(FxEmbedBackend(client=_FakeClient()), Backend)


def test_capabilities_are_tweet_and_user_profile_only() -> None:
    """Login-free capabilities are exactly {TWEET, USER_PROFILE} (R11.1, R4.1)."""
    backend = FxEmbedBackend(client=_FakeClient())

    assert backend.capabilities() == {Capability.TWEET, Capability.USER_PROFILE}
    assert Capability.USER_TIMELINE not in backend.capabilities()


# --- fetch_tweet -> Thread (R3.1, R3.2) ------------------------------------


def test_fetch_tweet_returns_thread_from_v2_envelope() -> None:
    """fetch_tweet routes to get_thread_v2 and maps the envelope to a Thread."""
    v2_payload = {
        "code": 200,
        "author": {"screen_name": "jack", "name": "jack"},
        "status": {
            "id": "20",
            "url": "https://x.com/jack/status/20",
            "text": "root",
            "created_at": "Tue Mar 21 20:50:14 +0000 2006",
            "created_timestamp": 1142974214,
            "author": {"screen_name": "jack", "name": "jack"},
            "replying_to": None,
        },
        "thread": [
            {
                "id": "20",
                "url": "https://x.com/jack/status/20",
                "text": "root",
                "created_at": "Tue Mar 21 20:50:14 +0000 2006",
                "created_timestamp": 1142974214,
                "author": {"screen_name": "jack", "name": "jack"},
                "replying_to": None,
            },
            {
                "id": "21",
                "url": "https://x.com/jack/status/21",
                "text": "reply",
                "created_at": "Tue Mar 21 20:51:14 +0000 2006",
                "created_timestamp": 1142974274,
                "author": {"screen_name": "jack", "name": "jack"},
                "replying_to": {"screen_name": "jack", "status": "20"},
            },
        ],
    }
    fake = _FakeClient(thread_v2=v2_payload)
    backend = FxEmbedBackend(client=fake)

    thread = backend.fetch_tweet("20")

    assert isinstance(thread, Thread)
    # Routed through the v2 thread endpoint with the requested id.
    assert fake.thread_v2_calls == ["20"]
    # root is the subject tweet; thread[0] duplicate is dropped -> 1 self-thread tweet.
    assert thread.root.id == "20"
    assert len(thread.tweets) == 1
    assert thread.tweets[0].id == "21"
    assert thread.tweets[0].replying_to == "20"


def test_fetch_tweet_single_tweet_yields_empty_self_thread() -> None:
    """A lone tweet (single-element thread) yields an empty tweets list (R3.2)."""
    status = {
        "id": "99",
        "url": "https://x.com/x/status/99",
        "text": "solo",
        "created_at": "Tue Mar 21 20:50:14 +0000 2006",
        "created_timestamp": 1142974214,
        "author": {"screen_name": "x", "name": "X"},
        "replying_to": None,
    }
    v2_payload = {
        "code": 200,
        "author": {"screen_name": "x", "name": "X"},
        "status": status,
        "thread": [status],
    }
    backend = FxEmbedBackend(client=_FakeClient(thread_v2=v2_payload))

    thread = backend.fetch_tweet("99")

    assert thread.root.id == "99"
    assert thread.tweets == []


# --- fetch_user_profile -> User (R3.3) -------------------------------------


def test_fetch_user_profile_maps_fixture_to_user() -> None:
    """fetch_user_profile maps the real profile fixture onto a User (R3.3)."""
    payload = _load_fixture("user-profile.json")
    fake = _FakeClient(user=payload)
    backend = FxEmbedBackend(client=fake)

    user = backend.fetch_user_profile("NASA")

    assert fake.user_calls == ["NASA"]
    assert isinstance(user, User)
    assert user.screen_name == "NASA"
    assert user.name == "NASA"
    assert user.id == "11348282"
    assert user.followers == 92377534
    assert user.following == 115
    assert user.tweets == 74343
    assert user.media_count == 28163
    assert user.location == "Pale Blue Dot"
    assert user.joined == "Wed Dec 19 20:20:32 +0000 2007"
    assert user.protected is False
    # verified is read from the nested verification { verified, type } object.
    assert user.verified is True
    assert user.avatar_url.startswith("https://pbs.twimg.com/profile_images/")
    assert user.banner_url.startswith("https://pbs.twimg.com/profile_banners/")


def test_map_api_user_defaults_when_verification_absent() -> None:
    """A profile without a verification object defaults verified to False (R3.3)."""
    user = map_api_user({"screen_name": "someone", "name": "Some One"})

    assert user.screen_name == "someone"
    assert user.name == "Some One"
    assert user.verified is False
    assert user.protected is False
    assert user.followers is None


# --- fetch_user_timeline capability gate (R4.1) ----------------------------


def test_fetch_user_timeline_raises_capability_error() -> None:
    """Login-free timeline requests fail fast with CapabilityError (R4.1)."""
    backend = FxEmbedBackend(client=_FakeClient())

    with pytest.raises(CapabilityError):
        # The backend must reject before any iteration begins; calling the
        # method is enough to trigger the fail-fast (it is not a generator).
        backend.fetch_user_timeline("NASA", limit=100)


def test_fetch_user_timeline_error_mentions_enhanced_mode() -> None:
    """The CapabilityError explains how to enable timeline fetching (R4.1, US-5)."""
    backend = FxEmbedBackend(client=_FakeClient())

    with pytest.raises(CapabilityError, match="Enhanced_Mode"):
        backend.fetch_user_timeline("NASA", limit=None)
