import random
from collections import Counter

from retrylib import RetryBudget, RetryError, RetryPolicy, compute_delay, run_with_retry


class VirtualClock:
    """Counts the delays a real client would sleep, without waiting."""

    def __init__(self):
        self.t = 0.0
        self.slept = []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


def make_service(fail_prob, seed):
    rng = random.Random(seed)
    calls = {"n": 0}

    def call():
        calls["n"] += 1
        if rng.random() < fail_prob:
            raise TimeoutError("upstream timeout")
        return "ok"

    return call, calls


print("2000 calls to a service that fails 50% of the time (delays computed, not slept)")
print(f"  {'attempts':>8} {'success':>8} {'mean tries':>11} {'mean wait/call':>15}")
for attempts in (1, 2, 3, 5):
    clock = VirtualClock()
    ok = tries = 0
    for i in range(2000):
        call, calls = make_service(0.5, i)
        try:
            run_with_retry(call, RetryPolicy(attempts=attempts, base_delay=0.1, jitter="full"),
                           sleep=clock.sleep)
            ok += 1
        except RetryError:
            pass
        tries += calls["n"]
    print(f"  {attempts:>8} {ok / 2000:>7.1%} {tries / 2000:>11.2f} "
          f"{sum(clock.slept) / 2000:>14.3f}s")

print("\nwhy jitter matters: 1000 clients all retry once after base_delay=1.0s")
for jitter in ("none", "full"):
    rng = random.Random(0)
    policy = RetryPolicy(attempts=2, base_delay=1.0, max_delay=1.0, jitter=jitter)
    times = [compute_delay(policy, 1, rng) for _ in range(1000)]
    buckets = Counter(int(t * 10) for t in times)     # 100 ms buckets
    print(f"  jitter={jitter:<5} peak {max(buckets.values()):>4} retries in one 100 ms bucket, "
          f"{len(buckets):>2}/10 buckets used")

print("\nretry budget against a dead dependency")
clock = VirtualClock()
budget = RetryBudget(max_retries=4, window_seconds=60, clock=lambda: clock.t)
call, calls = make_service(1.0, 0)
try:
    run_with_retry(call, RetryPolicy(attempts=50, base_delay=0.2, jitter="none"),
                   budget=budget, sleep=clock.sleep)
except RetryError as exc:
    print(f"  attempts={exc.attempts} calls={calls['n']} budget used={budget.used} "
          f"total wait={sum(clock.slept):.1f}s")
    print(f"  without a budget this call would have made 50 attempts "
          f"(waits {[round(compute_delay(RetryPolicy(base_delay=0.2, jitter='none'), a), 2) for a in (1, 2, 3, 4, 5)]} ...)")

print("\nbackoff schedule, base 0.1s, multiplier 2, cap 2.0s")
for jitter in ("none", "equal", "full"):
    policy = RetryPolicy(base_delay=0.1, max_delay=2.0, jitter=jitter)
    rng = random.Random(1)
    print(f"  {jitter:<5} " + "  ".join(f"{compute_delay(policy, a, rng):.3f}" for a in range(1, 8)))
