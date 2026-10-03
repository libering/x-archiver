"""Enhanced-mode (twscrape) integration test — SKIPPED BY DEFAULT (Task 15.3).

WHY THIS TEST IS SKIPPED BY DEFAULT
-----------------------------------
The enhanced timeline path (``TwscrapeBackend`` over the real twscrape package)
is flagged HIGH RISK / UNVERIFIED in the design: twscrape needs a real,
disposable-account cookie (``auth_token`` + ``ct0``) that we deliberately do
NOT ship, and exercising it makes live, authenticated network requests to X.
Per the design decision — "keep the enhanced integration test skipped-by-default
until a disposable cookie is available" — this test is gated behind BOTH an
explicit opt-in env var and the presence of a real cookie file, so:

* CI and ordinary ``pytest`` runs NEVER hit the network or need a cookie.
* A maintainer with a disposable account can opt in by exporting
  ``RUN_TWSCRAPE_IT=1`` and pointing ``X_ARCHIVER_TWSCRAPE_COOKIE`` at a valid
  cookies.json. Only then does the real path run.

The unit tests in ``test/unit/test_twscrape_backend.py`` cover the mapper and
backend wiring deterministically with a fake api; this file is reserved for the
last-mile, real-network verification that remains blocked on a cookie.

Validates (when opted in): Requirements R5.1, R5.2, R5.4, R6.6
"""

import os

import pytest

from x_archiver.backends.backoff import BackoffPolicy
from x_archiver.backends.base import Capability
from x_archiver.backends.twscrape_backend import TwscrapeBackend
from x_archiver.models import Tweet

# Opt-in gate: the test only runs when explicitly enabled AND a real cookie path
# is provided and exists. Absent either, it is skipped (never touches network).
_OPT_IN = os.getenv("RUN_TWSCRAPE_IT") == "1"
_COOKIE_PATH = os.getenv("X_ARCHIVER_TWSCRAPE_COOKIE", "")
_HAS_COOKIE = bool(_COOKIE_PATH) and os.path.isfile(_COOKIE_PATH)

pytestmark = pytest.mark.skipif(
    not (_OPT_IN and _HAS_COOKIE),
    reason=(
        "enhanced twscrape path is unverified and needs a disposable-account "
        "cookie: set RUN_TWSCRAPE_IT=1 and X_ARCHIVER_TWSCRAPE_COOKIE to a real "
        "cookies.json to run this real-network test"
    ),
)


def test_enhanced_timeline_against_real_twscrape():
    """Fetch a real, small timeline via the enhanced backend (opt-in only).

    Builds a real ``TwscrapeBackend`` (no injected api) from the provided
    cookie, fetches a tiny slice of a public timeline read-only, and asserts the
    backend maps live results into ``Tweet`` objects. Kept intentionally small
    (``limit=1``) to minimize load; the ``BackoffPolicy`` still throttles it.
    """
    screen_name = os.getenv("X_ARCHIVER_TWSCRAPE_TARGET", "jack")
    backend = TwscrapeBackend(_COOKIE_PATH, BackoffPolicy())

    assert backend.capabilities() == {Capability.USER_TIMELINE}

    tweets = list(backend.fetch_user_timeline(screen_name, limit=1))

    assert len(tweets) <= 1
    for tweet in tweets:
        assert isinstance(tweet, Tweet)
        assert tweet.id
        assert tweet.author.screen_name
