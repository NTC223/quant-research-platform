from __future__ import annotations

import random
from typing import Callable


class StageDeferred(Exception):
    def __init__(self, message_or_retry: str | int = 60, retry_after_s: int = 60):
        if isinstance(message_or_retry, int):
            self.retry_after_s = message_or_retry
            super().__init__(f"Stage 2 deferred, retry after {message_or_retry}s")
        else:
            self.retry_after_s = retry_after_s
            super().__init__(str(message_or_retry))


def jittered_delay(base_s: float, rng: Callable[[], float] | None = None) -> float:
    if rng is None:
        rng = random.random
    return base_s * (0.5 + rng())
