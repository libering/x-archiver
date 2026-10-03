"""Enhanced-mode rate-limiting safeguards (``BackoffPolicy``) for R6.

This module is **pure policy**: it encapsulates every Backoff_Protection rule
(R6) so the timeline-fetching logic in ``TwscrapeBackend`` stays clean and the
safeguards can be unit-tested deterministically in isolation. It deliberately
does NOT import ``twscrape`` or perform any I/O of its own — it only *decides*
how long to wait and whether to stop.

Backoff_Protection rules (R6):

======  ====================================================================
Rule    Behavior
======  ====================================================================
R6.1    Randomized inter-request delay in ``[min_delay_s, max_delay_s]``.
R6.2    Per-account soft request cap within a rolling ``window_seconds`` (900s
        = 15 minutes) window; reaching the cap forces a wait to the window
        edge before the next request is allowed.
R6.3    On HTTP 429: exponential backoff (doubling delay) plus an account
        cooldown state that blocks requests until it expires.
R6.4    Single concurrency. This policy never spawns threads; the backend
        issues exactly one request at a time. Enforced by construction /
        documented invariant (see ``CONCURRENCY``).
R6.5    Early stop when consecutive empty pages reach ``max_empty_pages`` OR
        the observed error rate exceeds ``error_rate_threshold``.
======  ====================================================================

Testability: the sleep function, monotonic clock, and random source are all
injected via the constructor. Tests pass a recording sleeper, a controllable
clock, and a seeded ``random.Random`` to assert delay bounds, window/cap
behavior, and 429 exponential-backoff/cooldown transitions without any real
time passing (no wall-clock flakiness).
"""

from __future__ import annotations

import random
import time
from collections import deque
from collections.abc import Callable

# R6.4: concurrency is fixed at 1. This module issues no concurrent work; the
# backend performs a single request at a time. Kept as a documented invariant
# so the safeguard is discoverable at the policy level.
CONCURRENCY: int = 1


class BackoffPolicy:
    """Conservative, read-only rate-limiting policy for Enhanced_Mode (R6).

    All timing dependencies are injected so behavior is fully deterministic
    under test. Field names/semantics follow the design's dataclass block.
    """

    def __init__(
        self,
        min_delay_s: float = 1.0,
        max_delay_s: float = 3.0,
        soft_cap_per_window: int = 50,
        window_seconds: int = 900,
        max_empty_pages: int = 3,
        error_rate_threshold: float = 0.5,
        cooldown_seconds: float = 900.0,
        base_backoff_s: float = 1.0,
        max_backoff_s: float = 300.0,
        *,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self._validate_bounds(min_delay_s, max_delay_s, soft_cap_per_window, window_seconds)

        # R6.1 randomized inter-request delay bounds.
        self.min_delay_s = min_delay_s
        self.max_delay_s = max_delay_s
        # R6.2 per-account soft cap within a rolling window.
        self.soft_cap_per_window = soft_cap_per_window
        self.window_seconds = window_seconds
        # R6.5 early-stop thresholds.
        self.max_empty_pages = max_empty_pages
        self.error_rate_threshold = error_rate_threshold
        # R6.3 cooldown + exponential backoff parameters.
        self.cooldown_seconds = cooldown_seconds
        self.base_backoff_s = base_backoff_s
        self.max_backoff_s = max_backoff_s

        # Injected dependencies (deterministic under test).
        self._sleep = sleeper
        self._clock = clock
        self._rng = rng if rng is not None else random.Random()

        # Mutable per-account state.
        # Timestamps (monotonic) of recent allowed requests, used for the
        # rolling-window soft cap (R6.2). Bounded by pruning to the window.
        self._request_times: deque[float] = deque()
        # Consecutive 429 count drives exponential backoff (R6.3).
        self._consecutive_429 = 0
        # Monotonic timestamp until which the account is in cooldown; 0.0
        # means "not in cooldown" (R6.3).
        self._cooldown_until = 0.0

    @staticmethod
    def _validate_bounds(
        min_delay_s: float,
        max_delay_s: float,
        soft_cap_per_window: int,
        window_seconds: int,
    ) -> None:
        """Fail fast on nonsensical policy bounds (R10.4, no silent clamping)."""
        if min_delay_s < 0 or max_delay_s < min_delay_s:
            raise ValueError("require 0 <= min_delay_s <= max_delay_s")
        if soft_cap_per_window < 1:
            raise ValueError("soft_cap_per_window must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")

    # -- R6.3 cooldown state (read-only accessors) -----------------------

    @property
    def in_cooldown(self) -> bool:
        """True while the account is cooling down after a 429 (R6.3)."""
        return self._clock() < self._cooldown_until

    @property
    def cooldown_until(self) -> float:
        """Monotonic timestamp when cooldown ends (0.0 if not cooling down)."""
        return self._cooldown_until

    @property
    def consecutive_429(self) -> int:
        """Number of consecutive HTTP 429 responses seen (R6.3)."""
        return self._consecutive_429

    # -- R6.1 / R6.2 pre-request gating ----------------------------------

    def sleep_before_request(self) -> None:
        """Wait before issuing the next request (R6.1, R6.2, R6.3).

        Ordering: honor any active cooldown first (R6.3), then enforce the
        rolling-window soft cap (R6.2), then apply the randomized inter-request
        delay (R6.1). Finally record the request timestamp for the window.
        """
        self._wait_out_cooldown()
        self._enforce_soft_cap()

        delay = self._rng.uniform(self.min_delay_s, self.max_delay_s)
        self._sleep(delay)

        self._request_times.append(self._clock())

    def _wait_out_cooldown(self) -> None:
        """Block until the 429 cooldown expires, if one is active (R6.3)."""
        remaining = self._cooldown_until - self._clock()
        if remaining > 0:
            self._sleep(remaining)

    def _enforce_soft_cap(self) -> None:
        """Block to the window edge once the soft cap is reached (R6.2).

        Prunes request timestamps older than ``window_seconds`` then, if the
        count within the window has reached the cap, sleeps until the oldest
        in-window request ages out.
        """
        self._prune_window()
        if len(self._request_times) >= self.soft_cap_per_window:
            oldest = self._request_times[0]
            wait = (oldest + self.window_seconds) - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._prune_window()

    def _prune_window(self) -> None:
        """Drop request timestamps older than the rolling window (R6.2)."""
        cutoff = self._clock() - self.window_seconds
        while self._request_times and self._request_times[0] <= cutoff:
            self._request_times.popleft()

    # -- R6.3 response handling ------------------------------------------

    def on_response(self, status_code: int) -> None:
        """React to a response's status code (R6.3).

        On 429: increment the consecutive-429 counter, sleep an exponential
        backoff delay, and (re)enter cooldown. Any non-429 response resets the
        consecutive-429 counter (a healthy response clears the streak).
        """
        if status_code == 429:
            self._consecutive_429 += 1
            self._sleep(self._current_backoff_s())
            self._cooldown_until = self._clock() + self.cooldown_seconds
        else:
            self._consecutive_429 = 0

    def _current_backoff_s(self) -> float:
        """Exponential backoff for the current 429 streak, capped (R6.3)."""
        # First 429 -> base; each subsequent consecutive 429 doubles it.
        raw = self.base_backoff_s * (2 ** (self._consecutive_429 - 1))
        return min(raw, self.max_backoff_s)

    # -- R6.5 early stop -------------------------------------------------

    def should_stop(self, empty_pages: int, error_rate: float) -> bool:
        """Whether the timeline loop should stop early (R6.5).

        Stops when consecutive empty pages reach ``max_empty_pages`` OR the
        observed ``error_rate`` exceeds ``error_rate_threshold``.
        """
        return (
            empty_pages >= self.max_empty_pages
            or error_rate > self.error_rate_threshold
        )
