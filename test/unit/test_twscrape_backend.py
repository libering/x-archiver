"""Unit tests for the enhanced twscrape backend + mapper (Task 15.3).

These tests exercise the HIGH-RISK enhanced path WITHOUT twscrape or any
network access, by driving ``TwscrapeBackend`` with an injected fake api client
and by loading the schema-reference fixture
``test/spike-samples/twscrape-tweet.json`` into attribute-access stand-ins
(``SimpleNamespace``). They lock in:

* Cookie preconditions (R5.2, R5.3): ``MissingCookieError`` when ``auth_token``
  or ``ct0`` is absent, when the file is missing, and successful construction
  for both supported cookies.json shapes (flat mapping + browser-export list).
* Timeline mapping (R5.1): ``fetch_user_timeline`` yields mapped ``Tweet``
  objects with correct fields (id, text, likes, author screen_name, photo url
  carrying ``?name=orig``, highest-bitrate mp4 video url, duration in seconds).
* Backoff wiring (R6): ``sleep_before_request`` is invoked exactly once per
  yielded tweet, and ``limit`` is honored.
* Capabilities (R6.6 / R11.1): ``capabilities() == {USER_TIMELINE}`` and both
  ``fetch_tweet`` / ``fetch_user_profile`` raise ``CapabilityError``.

Validates: Requirements R5.1, R5.2, R5.3, R5.4, R6.6
"""

import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from x_archiver.backends.backoff import BackoffPolicy
from x_archiver.backends.base import Capability
from x_archiver.backends.twscrape_backend import TwscrapeBackend
from x_archiver.errors import CapabilityError, MissingCookieError
from x_archiver.models import Tweet

_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "spike-samples"
    / "twscrape-tweet.json"
)


# --------------------------------------------------------------------------- #
# Fakes and fixture helpers                                                    #
# --------------------------------------------------------------------------- #
class RecordingSleeper:
    """Fake sleeper recording durations instead of sleeping (no real time)."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class FakeApi:
    """Minimal twscrape-api stand-in: read-only ``user_by_login`` + ``user_tweets``.

    ``user_by_login`` is async and resolves a user object exposing ``.id``.
    ``user_tweets`` is an async generator yielding twscrape-like tweet objects,
    mirroring twscrape's real async-generator contract so the backend's async
    traversal is exercised. Only these two READ calls exist (R6.6).
    """

    def __init__(self, uid: str, tweets: list[object]) -> None:
        self._uid = uid
        self._tweets = tweets
        self.user_tweets_calls: list[dict] = []

    async def user_by_login(self, screen_name: str) -> SimpleNamespace:
        return SimpleNamespace(id=self._uid, username=screen_name)

    async def user_tweets(self, uid: str, limit: int = -1):
        self.user_tweets_calls.append({"uid": uid, "limit": limit})
        for tweet in self._tweets:
            yield tweet


def _to_namespace(value: object) -> object:
    """Recursively wrap dicts/lists into attribute-access ``SimpleNamespace``.

    twscrape tweets are OBJECTS accessed by attribute, so the JSON fixture is
    converted to nested namespaces. Variant dicts inside ``media`` are left as
    dicts on purpose — the mapper reads variants via ``_attr`` which supports
    both shapes, so keeping them as dicts covers that branch too.
    """
    if isinstance(value, dict):
        return SimpleNamespace(
            **{key: _to_namespace(item) for key, item in value.items()}
        )
    if isinstance(value, list):
        return [_to_namespace(item) for item in value]
    return value


def _load_fixture_tweet() -> SimpleNamespace:
    """Load the schema-reference fixture as a twscrape-tweet stand-in.

    Strips the leading ``_note`` / ``_source`` / ``_field_mapping_*`` doc keys,
    converts the ``date`` (and nested ``user.created``) strings into real
    ``datetime`` objects so ``created_timestamp`` works, then wraps the whole
    thing as attribute-access namespaces.
    """
    raw = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    data = {k: v for k, v in raw.items() if not k.startswith("_")}
    data["date"] = _parse_dt(data["date"])
    if isinstance(data.get("user"), dict) and data["user"].get("created"):
        data["user"]["created"] = _parse_dt(data["user"]["created"])
    return _to_namespace(data)


def _parse_dt(text: str) -> datetime.datetime:
    """Parse the fixture's ``YYYY-MM-DD HH:MM:SS+00:00`` timestamp string."""
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M:%S%z")


def _write_cookies(tmp_path: Path, payload: object) -> str:
    """Write ``payload`` as cookies.json in ``tmp_path`` and return its path."""
    cookies = tmp_path / "cookies.json"
    cookies.write_text(json.dumps(payload), encoding="utf-8")
    return str(cookies)


def _valid_cookies_flat(tmp_path: Path) -> str:
    """Write a valid FLAT cookies.json ``{auth_token, ct0}``; return its path."""
    return _write_cookies(tmp_path, {"auth_token": "AUTH", "ct0": "CT0"})


# --------------------------------------------------------------------------- #
# R5.2 / R5.3 — cookie preconditions                                           #
# --------------------------------------------------------------------------- #
def test_missing_ct0_raises_missing_cookie_error(tmp_path):
    """Flat cookies.json without ``ct0`` fails fast at construction (R5.3)."""
    path = _write_cookies(tmp_path, {"auth_token": "AUTH"})
    with pytest.raises(MissingCookieError):
        TwscrapeBackend(path, BackoffPolicy(), api=FakeApi("1", []))


def test_missing_auth_token_raises_missing_cookie_error(tmp_path):
    """Flat cookies.json without ``auth_token`` fails fast (R5.3)."""
    path = _write_cookies(tmp_path, {"ct0": "CT0"})
    with pytest.raises(MissingCookieError):
        TwscrapeBackend(path, BackoffPolicy(), api=FakeApi("1", []))


def test_missing_cookie_file_raises_missing_cookie_error(tmp_path):
    """A non-existent cookies file fails fast with ``MissingCookieError`` (R5.3)."""
    missing = str(tmp_path / "does-not-exist.json")
    with pytest.raises(MissingCookieError):
        TwscrapeBackend(missing, BackoffPolicy(), api=FakeApi("1", []))


def test_valid_flat_cookies_construct_successfully(tmp_path):
    """A valid flat cookies.json constructs the backend (R5.2)."""
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), BackoffPolicy(), api=FakeApi("1", [])
    )
    assert backend.capabilities() == {Capability.USER_TIMELINE}


def test_valid_browser_export_cookies_construct_successfully(tmp_path):
    """A browser-export list of ``{name, value}`` entries constructs OK (R5.2)."""
    payload = [
        {"name": "auth_token", "value": "AUTH"},
        {"name": "ct0", "value": "CT0"},
        {"name": "guest_id", "value": "ignored"},
    ]
    backend = TwscrapeBackend(
        _write_cookies(tmp_path, payload), BackoffPolicy(), api=FakeApi("1", [])
    )
    assert backend.capabilities() == {Capability.USER_TIMELINE}


# --------------------------------------------------------------------------- #
# R5.1 — timeline mapping against the schema-reference fixture                 #
# --------------------------------------------------------------------------- #
def test_timeline_maps_fixture_fields(tmp_path):
    """``fetch_user_timeline`` yields mapped ``Tweet`` objects (R5.1).

    Two copies of the reference tweet are returned by the fake api; assert the
    mapped fields (id, text, likes, author, photo ?name=orig, best mp4 video
    url, duration in seconds) match the fixture.
    """
    fixture = _load_fixture_tweet()
    api = FakeApi("1234567890", [fixture, _load_fixture_tweet()])
    backend = TwscrapeBackend(_valid_cookies_flat(tmp_path), BackoffPolicy(), api=api)

    tweets = list(backend.fetch_user_timeline("example_user", limit=None))

    assert len(tweets) == 2
    tweet = tweets[0]
    assert isinstance(tweet, Tweet)
    assert tweet.id == "1600000000000000000"
    assert tweet.text == "Synthetic placeholder tweet text for schema reference."
    assert tweet.likes == 100
    assert tweet.retweets == 12
    assert tweet.replies == 5
    assert tweet.author.screen_name == "example_user"
    assert tweet.author.verified is True  # 'blue' badge maps to verified.
    assert tweet.created_timestamp == 1673807400  # 2023-01-15 18:30:00+00:00

    photo = tweet.media.photos[0]
    assert photo.url.endswith("?name=orig")
    assert photo.width == 0 and photo.height == 0

    video = tweet.media.videos[0]
    # Highest-bitrate mp4 variant (2176000 > 832000) is chosen.
    assert video.url.endswith("1280x720/EXAMPLE.mp4")
    assert video.format == "video/mp4"
    assert video.duration == 30.0  # 30000 ms -> 30.0 s


def test_unknown_user_yields_no_tweets(tmp_path):
    """When ``user_by_login`` resolves no id, the timeline is empty (R5.1)."""

    class NoUserApi(FakeApi):
        async def user_by_login(self, screen_name: str):
            return None

    api = NoUserApi("x", [_load_fixture_tweet()])
    backend = TwscrapeBackend(_valid_cookies_flat(tmp_path), BackoffPolicy(), api=api)
    assert list(backend.fetch_user_timeline("ghost", limit=None)) == []


# --------------------------------------------------------------------------- #
# R6 — backoff invoked per request, and limit honored                          #
# --------------------------------------------------------------------------- #
def _fast_backoff(sleeper: RecordingSleeper) -> BackoffPolicy:
    """A backoff policy with a recording sleeper and a fixed 0s delay.

    A seeded rng plus ``min==max==0`` keeps the randomized delay at exactly 0
    so each ``sleep_before_request`` records a single 0.0 entry — one per
    request — with no real time passing.
    """
    return BackoffPolicy(min_delay_s=0.0, max_delay_s=0.0, sleeper=sleeper)


def test_backoff_invoked_once_per_yielded_tweet(tmp_path):
    """``sleep_before_request`` fires exactly once per yielded tweet (R6)."""
    sleeper = RecordingSleeper()
    api = FakeApi("1", [_load_fixture_tweet(), _load_fixture_tweet()])
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), _fast_backoff(sleeper), api=api
    )

    tweets = list(backend.fetch_user_timeline("example_user", limit=None))

    assert len(tweets) == 2
    assert len(sleeper.calls) == 2  # one pre-request delay per mapped tweet.


def test_limit_is_honored(tmp_path):
    """``limit=1`` yields only one tweet and backs off only once (R5.1, R6)."""
    sleeper = RecordingSleeper()
    api = FakeApi("1", [_load_fixture_tweet(), _load_fixture_tweet()])
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), _fast_backoff(sleeper), api=api
    )

    tweets = list(backend.fetch_user_timeline("example_user", limit=1))

    assert len(tweets) == 1
    assert len(sleeper.calls) == 1


# --------------------------------------------------------------------------- #
# R6.6 / R11.1 — capabilities and rejected operations                          #
# --------------------------------------------------------------------------- #
def test_capabilities_is_timeline_only(tmp_path):
    """Enhanced backend advertises timeline capability only (R11.1)."""
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), BackoffPolicy(), api=FakeApi("1", [])
    )
    assert backend.capabilities() == {Capability.USER_TIMELINE}


def test_fetch_tweet_raises_capability_error(tmp_path):
    """Single-tweet fetch is rejected: it belongs to the FxEmbed backend (R4.1)."""
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), BackoffPolicy(), api=FakeApi("1", [])
    )
    with pytest.raises(CapabilityError):
        backend.fetch_tweet("123")


def test_fetch_user_profile_raises_capability_error(tmp_path):
    """Profile fetch is rejected: it belongs to the FxEmbed backend (R4.1)."""
    backend = TwscrapeBackend(
        _valid_cookies_flat(tmp_path), BackoffPolicy(), api=FakeApi("1", [])
    )
    with pytest.raises(CapabilityError):
        backend.fetch_user_profile("example_user")


# --------------------------------------------------------------------------- #
# R9.4 — provenance label                                                      #
# --------------------------------------------------------------------------- #
def test_mapped_tweet_has_twscrape_fetch_source():
    """Tweets mapped from twscrape objects are labeled ``twscrape`` (R9.4)."""
    from x_archiver.backends.twscrape_mapper import map_twscrape_tweet
    from x_archiver.models import to_json_dict

    tweet = map_twscrape_tweet(_load_fixture_tweet())

    assert tweet.fetch_source == "twscrape"
    assert to_json_dict(tweet)["fetch_source"] == "twscrape"
