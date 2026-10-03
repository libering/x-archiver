"""Unit tests for the enhanced-mode ``BackoffPolicy`` (Task 14).

These tests lock in every Backoff_Protection rule (R6) deterministically by
injecting fakes for the three timing dependencies — a recording sleeper, a
manually advanced monotonic clock, and a seeded/scripted ``random.Random`` —
so no real time passes and there is no wall-clock flakiness:

* R6.1 delay bounds: ``sleep_before_request`` sleeps a value within
  ``[min_delay_s, max_delay_s]`` across several calls.
* R6.2 soft cap: after ``soft_cap_per_window`` requests inside the window, the
  next request blocks (sleeps) until the oldest request ages out.
* R6.3 429 handling: consecutive 429s raise the backoff delay exponentially and
  set the cooldown state; a healthy response clears the 429 streak.
* R6.4 single concurrency: the documented invariant ``CONCURRENCY == 1``.
* R6.5 early stop: ``should_stop`` is True at/above the empty-page cap or above
  the error-rate threshold, and False otherwise.

Validates: Requirements R6.1, R6.2, R6.3, R6.4, R6.5
"""

import random

import pytest

from x_archiver.backends.backoff import CONCURRENCY, BackoffPolicy


class RecordingSleeper:
    """Fake sleeper that records requested durations instead of sleeping."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class FakeClock:
    """Manually advanced monotonic clock for deterministic window tests."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_policy(**overrides):
    """Build a policy wired with fakes; return (policy, sleeper, clock)."""
    sleeper = RecordingSleeper()
    clock = FakeClock()
    rng = overrides.pop("rng", random.Random(1234))
    policy = BackoffPolicy(
        sleeper=sleeper,
        clock=clock,
        rng=rng,
        **overrides,
    )
    return policy, sleeper, clock


# --- R6.1 randomized inter-request delay bounds --------------------------


def test_sleep_before_request_delay_within_bounds():
    """R6.1: each pre-request sleep is within [min_delay_s, max_delay_s]."""
    policy, sleeper, _ = _make_policy(min_delay_s=1.0, max_delay_s=3.0)

    for _ in range(20):
        policy.sleep_before_request()

    assert len(sleeper.calls) == 20
    for slept in sleeper.calls:
        assert 1.0 <= slept <= 3.0


def test_delay_bounds_respect_custom_range():
    """R6.1: custom bounds are honored (degenerate zero-width range)."""
    policy, sleeper, _ = _make_policy(min_delay_s=2.0, max_delay_s=2.0)

    policy.sleep_before_request()

    assert sleeper.calls == [2.0]


# --- R6.2 per-account soft cap within a rolling window -------------------


def test_soft_cap_blocks_until_window_edge():
    """R6.2: reaching the cap forces a wait until the oldest request ages out."""
    policy, sleeper, clock = _make_policy(
        min_delay_s=0.0,
        max_delay_s=0.0,
        soft_cap_per_window=3,
        window_seconds=900,
    )

    # Three allowed requests at t=0, 10, 20 (no window wait yet).
    policy.sleep_before_request()
    clock.advance(10)
    policy.sleep_before_request()
    clock.advance(10)
    policy.sleep_before_request()

    # With zero-width jitter, the only sleeps so far are the (0.0) jitters.
    assert all(s == 0.0 for s in sleeper.calls)

    # Fourth request at t=20 hits the cap: must wait until oldest (t=0) ages
    # out at t=900 -> wait ~= 880s.
    sleeper.calls.clear()
    policy.sleep_before_request()

    window_waits = [s for s in sleeper.calls if s > 0.0]
    assert window_waits == [880.0]


def test_soft_cap_does_not_block_when_requests_age_out():
    """R6.2: old requests outside the window do not count toward the cap."""
    policy, sleeper, clock = _make_policy(
        min_delay_s=0.0,
        max_delay_s=0.0,
        soft_cap_per_window=2,
        window_seconds=900,
    )

    policy.sleep_before_request()
    policy.sleep_before_request()
    # Advance well past the window so both prior requests age out.
    clock.advance(1000)

    sleeper.calls.clear()
    policy.sleep_before_request()

    # No positive window wait: the window is empty again.
    assert all(s == 0.0 for s in sleeper.calls)


# --- R6.3 429 exponential backoff + cooldown transition ------------------


def test_on_429_sets_cooldown_and_exponential_backoff():
    """R6.3: consecutive 429s double the backoff and enter cooldown."""
    policy, sleeper, clock = _make_policy(
        base_backoff_s=1.0,
        max_backoff_s=300.0,
        cooldown_seconds=900.0,
    )

    assert policy.in_cooldown is False

    policy.on_response(429)
    assert policy.consecutive_429 == 1
    assert policy.in_cooldown is True
    assert policy.cooldown_until == 900.0
    assert sleeper.calls[-1] == 1.0  # base backoff

    policy.on_response(429)
    assert policy.consecutive_429 == 2
    assert sleeper.calls[-1] == 2.0  # doubled

    policy.on_response(429)
    assert policy.consecutive_429 == 3
    assert sleeper.calls[-1] == 4.0  # doubled again


def test_backoff_is_capped():
    """R6.3: exponential backoff never exceeds max_backoff_s."""
    policy, sleeper, _ = _make_policy(base_backoff_s=1.0, max_backoff_s=5.0)

    for _ in range(10):
        policy.on_response(429)

    assert sleeper.calls[-1] == 5.0


def test_cooldown_expires_as_clock_advances():
    """R6.3: cooldown clears once the clock passes cooldown_until."""
    policy, _, clock = _make_policy(cooldown_seconds=900.0)

    policy.on_response(429)
    assert policy.in_cooldown is True

    clock.advance(900.0)
    assert policy.in_cooldown is False


def test_healthy_response_resets_429_streak():
    """R6.3: a non-429 response clears the consecutive-429 counter."""
    policy, _, _ = _make_policy()

    policy.on_response(429)
    policy.on_response(429)
    assert policy.consecutive_429 == 2

    policy.on_response(200)
    assert policy.consecutive_429 == 0


def test_sleep_before_request_waits_out_active_cooldown():
    """R6.3: a pending request first sleeps the remaining cooldown time."""
    policy, sleeper, clock = _make_policy(
        min_delay_s=0.0,
        max_delay_s=0.0,
        cooldown_seconds=900.0,
    )

    policy.on_response(429)  # cooldown_until = 900
    clock.advance(100)  # 800s of cooldown remain
    sleeper.calls.clear()

    policy.sleep_before_request()

    assert 800.0 in sleeper.calls


# --- R6.4 single concurrency (documented invariant) ----------------------


def test_concurrency_is_single():
    """R6.4: concurrency is fixed at 1."""
    assert CONCURRENCY == 1


# --- R6.5 early stop on empty pages / error rate -------------------------


@pytest.mark.parametrize(
    ("empty_pages", "error_rate", "expected"),
    [
        (0, 0.0, False),
        (2, 0.0, False),  # below empty-page cap (3)
        (3, 0.0, True),  # at empty-page cap
        (4, 0.0, True),  # above empty-page cap
        (0, 0.5, False),  # at threshold, not above
        (0, 0.51, True),  # above threshold
        (3, 0.9, True),  # both conditions
    ],
)
def test_should_stop_conditions(empty_pages, error_rate, expected):
    """R6.5: stop at/above the empty-page cap OR above the error threshold."""
    policy, _, _ = _make_policy(max_empty_pages=3, error_rate_threshold=0.5)

    assert policy.should_stop(empty_pages, error_rate) is expected


# --- constructor validation ----------------------------------------------


def test_invalid_delay_bounds_rejected():
    """Guard: max_delay_s must not be below min_delay_s."""
    with pytest.raises(ValueError):
        BackoffPolicy(min_delay_s=3.0, max_delay_s=1.0)


def test_invalid_soft_cap_rejected():
    """Guard: soft cap must be at least 1."""
    with pytest.raises(ValueError):
        BackoffPolicy(soft_cap_per_window=0)
