import random

import pytest

from retrylib import RetryBudget, RetryError, RetryPolicy, compute_delay, run_with_retry, with_retry


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


def flaky(failures, exc=ValueError):
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] <= failures:
            raise exc(f"fail {calls['n']}")
        return "ok"

    return fn, calls


def test_success_first_time_makes_one_attempt():
    clock = FakeClock()
    result, attempts, delays = run_with_retry(lambda: 42, RetryPolicy(), sleep=clock.sleep)
    assert (result, attempts, delays) == (42, 1, [])
    assert clock.slept == []


def test_retries_until_success_and_records_delays():
    clock = FakeClock()
    fn, calls = flaky(2)
    policy = RetryPolicy(attempts=4, base_delay=0.1, jitter="none")
    result, attempts, delays = run_with_retry(fn, policy, sleep=clock.sleep)
    assert result == "ok"
    assert attempts == 3
    assert calls["n"] == 3
    assert delays == pytest.approx([0.1, 0.2])
    assert clock.slept == pytest.approx([0.1, 0.2])


def test_gives_up_and_raises_retry_error():
    clock = FakeClock()
    fn, calls = flaky(10)
    with pytest.raises(RetryError) as info:
        run_with_retry(fn, RetryPolicy(attempts=3, base_delay=0.5, jitter="none"), sleep=clock.sleep)
    err = info.value
    assert err.attempts == 3
    assert calls["n"] == 3
    assert err.delays == pytest.approx([0.5, 1.0])
    assert isinstance(err.last_exception, ValueError)


def test_non_retryable_error_propagates_immediately():
    clock = FakeClock()
    fn, calls = flaky(5, exc=KeyError)
    with pytest.raises(KeyError):
        run_with_retry(fn, RetryPolicy(attempts=5, retry_on=(ValueError,)), sleep=clock.sleep)
    assert calls["n"] == 1
    assert clock.slept == []


def test_delays_grow_and_respect_max():
    policy = RetryPolicy(attempts=10, base_delay=0.1, max_delay=0.5, jitter="none")
    assert [round(compute_delay(policy, a), 6) for a in range(1, 6)] == [0.1, 0.2, 0.4, 0.5, 0.5]


def test_full_jitter_stays_in_range():
    policy = RetryPolicy(base_delay=1.0, jitter="full")
    rng = random.Random(0)
    vals = [compute_delay(policy, 1, rng) for _ in range(200)]
    assert all(0.0 <= v <= 1.0 for v in vals)
    assert max(vals) > 0.8 and min(vals) < 0.2


def test_equal_jitter_keeps_the_lower_half():
    policy = RetryPolicy(base_delay=1.0, jitter="equal")
    rng = random.Random(1)
    vals = [compute_delay(policy, 1, rng) for _ in range(200)]
    assert all(0.5 <= v <= 1.0 for v in vals)


def test_bad_policy_values_raise():
    with pytest.raises(ValueError):
        RetryPolicy(attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(jitter="sometimes")
    with pytest.raises(ValueError):
        RetryPolicy(base_delay=-1)
    with pytest.raises(ValueError):
        RetryPolicy(multiplier=0.5)


def test_budget_stops_retrying():
    clock = FakeClock()
    budget = RetryBudget(max_retries=2, window_seconds=60, clock=clock.monotonic)
    fn, calls = flaky(10)
    with pytest.raises(RetryError) as info:
        run_with_retry(fn, RetryPolicy(attempts=6, base_delay=1.0, jitter="none"),
                       budget=budget, sleep=clock.sleep)
    assert info.value.attempts == 3        # first try + two allowed retries
    assert budget.used == 2


def test_budget_window_expires():
    clock = FakeClock()
    budget = RetryBudget(max_retries=1, window_seconds=10, clock=clock.monotonic)
    assert budget.acquire() is True
    assert budget.acquire() is False
    clock.t += 11
    assert budget.acquire() is True


def test_decorator_returns_value_and_tracks_attempts():
    clock = FakeClock()
    fn, calls = flaky(1)

    @with_retry(RetryPolicy(attempts=3, base_delay=0.01, jitter="none"), sleep=clock.sleep)
    def call():
        return fn()

    assert call() == "ok"
    assert call.last_attempts == 2
