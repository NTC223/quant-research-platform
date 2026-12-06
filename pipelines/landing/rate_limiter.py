import time
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self,
        delay_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._delay_seconds = delay_seconds
        self._clock = clock
        self._sleeper = sleeper
        self._next_allowed_at: float | None = None

    def wait(self) -> None:
        if self._delay_seconds <= 0:
            return
        now = self._clock()
        if self._next_allowed_at is not None and now < self._next_allowed_at:
            self._sleeper(self._next_allowed_at - now)
            now = self._next_allowed_at
        self._next_allowed_at = now + self._delay_seconds
