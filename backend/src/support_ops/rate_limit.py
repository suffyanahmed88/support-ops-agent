"""Fixed-window rate limiting, held in memory.

Counters are per process: N API processes allow up to N times the configured rate.
The number of tracked keys is capped, and the oldest is forgotten first.
"""

import math
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable

from support_ops.errors import RateLimitedError

WINDOW_SECONDS = 60.0


class RateLimiter:
    def __init__(
        self,
        per_minute: int,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = per_minute
        self._max_keys = max_keys
        self._clock = clock
        self._windows: OrderedDict[Hashable, tuple[float, int]] = OrderedDict()

    def hit(self, key: Hashable) -> None:
        """Count one request, or raise if ``key`` has used up its window."""
        now = self._clock()
        started, count = self._windows.get(key, (now, 0))
        if now - started >= WINDOW_SECONDS:
            del self._windows[key]
            started, count = now, 0
        if count >= self._limit:
            raise RateLimitedError(math.ceil(started + WINDOW_SECONDS - now))
        self._windows[key] = (started, count + 1)
        if len(self._windows) > self._max_keys:
            self._windows.popitem(last=False)
