# retry-backoff-patterns

Retry with exponential backoff, three jitter modes, and a rolling retry budget, with sleep and randomness injected so the tests assert the exact delays instead of waiting for them.

## What is here

- `retrylib/core.py` - `RetryPolicy` (attempts, base delay, multiplier, cap, jitter, retryable exception types), `compute_delay`, `RetryBudget` (N retries per window), `run_with_retry` returning `(result, attempts, delays)`, `RetryError`, and a `with_retry` decorator.
- `tests/test_retry.py` - success on the first try, retry-until-success with exact delays, giving up, non-retryable errors passing straight through, growth and capping, full and equal jitter bounds, budget exhaustion and window expiry, decorator behaviour.
- `demo.py` - success rate and computed wait against attempt count, the jitter clustering comparison, a budget against a dead dependency, and the backoff schedule.

## Run it

```
python3 -m pytest -q     # standard library only
python3 demo.py
```

## Real output (`python3 demo.py`, this machine)

```
2000 calls to a service that fails 50% of the time (delays computed, not slept)
  attempts  success  mean tries  mean wait/call
         1   48.0%        1.00          0.000s
         2   73.9%        1.52          0.026s
         3   87.1%        1.78          0.052s
         5   97.5%        1.97          0.103s

why jitter matters: 1000 clients all retry once after base_delay=1.0s
  jitter=none  peak 1000 retries in one 100 ms bucket,  1/10 buckets used
  jitter=full  peak  114 retries in one 100 ms bucket, 10/10 buckets used

retry budget against a dead dependency
  attempts=5 calls=5 budget used=4 total wait=3.0s
  without a budget this call would have made 50 attempts (waits [0.2, 0.4, 0.8, 1.6, 3.2] ...)

backoff schedule, base 0.1s, multiplier 2, cap 2.0s
  none  0.100  0.200  0.400  0.800  1.600  2.000  2.000
  equal 0.057  0.185  0.353  0.502  1.196  1.449  1.652
  full  0.013  0.169  0.306  0.204  0.793  0.899  1.303
```

Tests: `11 passed in 0.01s`

## What the numbers say

- Against a service that fails half the time, retries do what the arithmetic says: 48.0% success with no retry, 87.1% with three attempts (theory 87.5%), 97.5% with five (theory 96.9%). The cost is 1.97 attempts and 0.103 s of computed wait per call.
- Jitter is not decoration. With `jitter=none`, 1000 clients retrying after 1.0 s all land in the same 100 ms bucket, which is how a retry storm turns one blip into an outage. Full jitter spreads the same retries across all ten buckets with a peak of 114.
- The budget cuts a hopeless call from 50 attempts to 5 (one try plus four retries) and 3.0 s of waiting, then gives up with `RetryError` carrying the attempt count and the last exception.
- The schedule table shows the cap working: with a 2.0 s ceiling, `jitter=none` goes 0.1, 0.2, 0.4, 0.8, 1.6, 2.0, 2.0. Equal and full jitter stay at or below those values by construction.

## Limits

- The demo's delays are computed, not slept: a `VirtualClock` accumulates what a real client would wait. Nothing here measures real socket timeouts.
- The budget is per-process and in memory, so it does not coordinate across replicas; a distributed budget needs a shared counter.
- No circuit breaker, no half-open probing, no per-error-class policy, no async support. Those are separate patterns.
- `retry_on` matches on exception type only; a retry on `ValueError` from a bug will happily burn every attempt.
