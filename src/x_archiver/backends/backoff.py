"""Enhanced-mode request pacing (``BackoffPolicy``) for R6.

Pure policy: it decides how long to wait and whether to stop, and does no I/O
and no ``twscrape`` import. The sleep function, clock and random source are
injected so tests run without real time passing.

Rules kept here:

======  ====================================================================
R6.1    Randomized inter-request delay in ``[min_delay_s, max_delay_s]``.
R6.2    Soft request cap within a rolling ``window_seconds`` window; reaching
        it waits until the oldest request leaves the window.
R6.5    Early stop when consecutive empty pages reach ``max_empty_pages`` or
        the error rate exceeds ``error_rate_threshold``.
======  ====================================================================

R6.4 (one request at a time) holds by construction: nothing here is concurrent.
There is no HTTP 429 handling: twscrape does not expose response codes to this
backend, so a cooldown/exponential-backoff state would never be driven.
"""

from __future__ import annotations

import random
import time
from collections import deque
from collections.abc import Callable


class BackoffPolicy:
    """Conservative pacing policy for Enhanced_Mode (R6)."""

    def __init__(
        self,
        min_delay_s: float = 1.0,
        max_delay_s: float = 3.0,
        soft_cap_per_window: int = 50,
        window_seconds: int = 900,
        max_empty_pages: int = 3,
        error_rate_threshold: float = 0.5,
        *,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self._validate_bounds(min_delay_s, max_delay_s, soft_cap_per_window, window_seconds)
        self.min_delay_s = min_delay_s
        self.max_delay_s = max_delay_s
        self.soft_cap_per_window = soft_cap_per_window
        self.window_seconds = window_seconds
        self.max_empty_pages = max_empty_pages
        self.error_rate_threshold = error_rate_threshold

        self._sleep = sleeper
        self._clock = clock
        self._rng = rng if rng is not None else random.Random()
        # Monotonic timestamps of recent requests, pruned to the window (R6.2).
        self._request_times: deque[float] = deque()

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

    def sleep_before_request(self) -> None:
        """Wait before the next request: window cap (R6.2), then random delay (R6.1)."""
        self._enforce_soft_cap()
        self._sleep(self._rng.uniform(self.min_delay_s, self.max_delay_s))
        self._request_times.append(self._clock())

    def _enforce_soft_cap(self) -> None:
        """Block to the window edge once the soft cap is reached (R6.2)."""
        self._prune_window()
        if len(self._request_times) >= self.soft_cap_per_window:
            wait = (self._request_times[0] + self.window_seconds) - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._prune_window()

    def _prune_window(self) -> None:
        """Drop request timestamps older than the rolling window (R6.2)."""
        cutoff = self._clock() - self.window_seconds
        while self._request_times and self._request_times[0] <= cutoff:
            self._request_times.popleft()

    def should_stop(self, empty_pages: int, error_rate: float) -> bool:
        """Whether the timeline loop should stop early (R6.5)."""
        return empty_pages >= self.max_empty_pages or error_rate > self.error_rate_threshold
