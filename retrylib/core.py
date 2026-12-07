"""Retry with exponential backoff, jitter and a retry budget.

Sleep and the random source are injected, so the tests run instantly and can
assert the exact delays a real client would wait.
"""
from __future__ import annotations

import functools
import random
import time
from dataclasses import dataclass, field


class RetryError(Exception):
    def __init__(self, attempts: int, last: BaseException, delays: list[float]):
        super().__init__(f"gave up after {attempts} attempts; last error: {last!r}")
        self.attempts = attempts
        self.last_exception = last
        self.delays = delays


@dataclass
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.1
    max_delay: float = 10.0
    jitter: str = "full"          # "none" | "full" | "equal"
    retry_on: tuple = (Exception,)
    multiplier: float = 2.0

    def __post_init__(self):
        if self.attempts < 1:
            raise ValueError("attempts must be >= 1")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("delays must be >= 0")
        if self.jitter not in ("none", "full", "equal"):
            raise ValueError("jitter must be 'none', 'full' or 'equal'")
        if self.multiplier < 1:
            raise ValueError("multiplier must be >= 1")


def compute_delay(policy: RetryPolicy, attempt: int, rng: random.Random | None = None) -> float:
    """Delay before retry number `attempt` (1-based)."""
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    raw = min(policy.base_delay * (policy.multiplier ** (attempt - 1)), policy.max_delay)
    if policy.jitter == "none":
        return raw
    rng = rng or random
    if policy.jitter == "full":
        return rng.uniform(0.0, raw)
    return raw / 2.0 + rng.uniform(0.0, raw / 2.0)


class RetryBudget:
    """Cap on retries per rolling window, so a failing dependency cannot be hammered."""

    def __init__(self, max_retries: int = 10, window_seconds: float = 60.0, clock=time.monotonic):
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.max_retries = max_retries
        self.window = window_seconds
        self.clock = clock
        self._times: list[float] = []

    def _prune(self):
        now = self.clock()
        self._times = [t for t in self._times if now - t < self.window]

    def acquire(self) -> bool:
        self._prune()
        if len(self._times) >= self.max_retries:
            return False
        self._times.append(self.clock())
        return True

    @property
    def used(self) -> int:
        self._prune()
        return len(self._times)


def run_with_retry(fn, policy: RetryPolicy | None = None, budget: RetryBudget | None = None,
                   sleep=time.sleep, rng: random.Random | None = None):
    """Call fn() until it succeeds. Returns (result, attempts, delays)."""
    policy = policy or RetryPolicy()
    delays: list[float] = []
    last: BaseException | None = None
    for attempt in range(1, policy.attempts + 1):
        try:
            return fn(), attempt, delays
        except policy.retry_on as exc:      # only the listed errors are retried
            last = exc
            if attempt == policy.attempts:
                break
            if budget is not None and not budget.acquire():
                raise RetryError(attempt, exc, delays) from exc
            delay = compute_delay(policy, attempt, rng)
            delays.append(delay)
            sleep(delay)
    raise RetryError(policy.attempts, last, delays)


def with_retry(policy: RetryPolicy | None = None, budget: RetryBudget | None = None,
               sleep=time.sleep, rng: random.Random | None = None):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            result, attempts, _ = run_with_retry(lambda: fn(*args, **kwargs), policy, budget, sleep, rng)
            wrapper.last_attempts = attempts
            return result

        wrapper.last_attempts = 0
        return wrapper

    return decorator
