# Pacing test against the 403 wall — 2026-12-18

Order: Main, 2026-12-18 05:00Z. One change at a time; record the 403 count per round;
keep the slower settings permanently if the wall drops without the round blowing past the
fetch budget; never touch what the reader sees; do not touch the user agent unless pacing
proves nothing. Report after three rounds under the new settings.

## What the 403 wall is (measured 2026-12-18 04:59Z from outside the runner)

- Round 04:51:39Z: 33 sources answered 403, zero network errors, published 365/398.
- The same 33 sources answered 403 in round 03:46:30Z: 33 of 33 identical.
  In the rounds between (03:51, 04:05, 04:24, 04:46) they were healthy.
- DNS (Google DoH, public): 32 of the 33 domains resolve into four /24 blocks of one
  shared hosting provider — 147.79.120.0/24 (17), 77.37.76.0/24 (17),
  92.112.198.0/24 (17), 148.135.128.0/24 (13). The exception is saispress.com
  (2.57.91.248, 84.32.84.202).
- The other cluster seen earlier (hespress-ar/en/fr, lamarocaine, marocentreprise,
  sefroupress-com, telquel-ma, tetouan44) is entirely behind Cloudflare
  (104.x / 172.67.x) and does not overlap the 33.

So the 403 set does not change at random: it repeats as two stable clusters, each tied to
one piece of infrastructure. That is why this is worth a pacing test.

## Change 1 (2026-12-18 05:00Z): stagger 0.15s -> 0.35s

- fetch.py: the per-request `time.sleep(0.15)` in `get()` became `STAGGER_S = 0.35`.
- Worker count untouched (6 direct, 2 gnews). Nothing else changed. Reader-facing
  honesty untouched: the header line and the 380 threshold stay exactly as they are.

## Baseline (before the change)

| round (UTC) | ok/398 | 403 | network errors | elapsed s | budget hit |
|---|---|---|---|---|---|
| 04:24:58 | 397 | 0 | 0 | 226.4 | no |
| 04:46:10 | 397 | 0 | 0 | — | no |
| 04:51:39 | 365 | 33 | 0 | 249.6 | no |
| 03:46:30 | 363 | 33 | — | — | — |
| 03:39:41 | ~ | 7 | — | — | — |
| 02:19:46 | 242 | 8 | 58 | 1097.1 | yes |

## Rounds under the new setting (0.35)

| round (UTC) | ok/398 | 403 | 503 | network errors | elapsed s | budget hit | note |
|---|---|---|---|---|---|---|---|
| 05:27:06 | 396 | 0 | 0 | 2 | 358.5 | no | ordinary round |
| 05:55:56 | 295 | 0 | 23 | 51 | 873.4 | YES | storm round; 29 feeds never attempted; retry pass never started (stopped=skipped_no_budget) |

The 05:05:19 round (396/398, 0x403, 325.8s) is NOT part of the test: its run started at
04:59:36, before the change was committed at 05:00:49.

## Conclusion — REVERTED (Main's order 2026-12-18 06:02Z, applied 06:05Z)

STAGGER_S is back to 0.15. Why the trade was refused:

- Ordinary round time: 226-250s before, 358s after, about 40% slower on every ordinary
  round, to protect against a wall that only appears on storm rounds and clears itself.
- The storm round under the new setting published 295/398 (below the 300 floor, so
  `partial_blocked`), with 29 feeds never attempted and the network retry pass never
  starting at all. A 403 wall on one shared host costs fewer sources than that.
- The 403 count did drop to zero in both rounds under the new setting, but TWO rounds is
  not enough to prove causation: the wall is intermittent (03:46 and 04:51 had it;
  03:51, 04:05, 04:24, 04:46 did not), so a clean pair could simply be a quiet window.

Accepted loss: the 403 wall on that one shared host, and the Cloudflare cluster. The page
already tells the reader the truth with the honest line, and the next round recovers.

## Post-revert rounds (STAGGER_S = 0.15 again)

| round (UTC) | ok/398 | 403 | network errors | elapsed s | budget hit |
|---|---|---|---|---|---|
| 06:27:36 | 392 | 3 | 2 | 381.1 | no |
| 06:46:00 | 397 | 0 | 1 | 290.3 | no |

The check the revert was meant to answer did not come out clean: two ordinary rounds after
the revert took 381.1s and 290.3s, so the band did not narrow back to 226-250s. One round
before the change also took 325.8s. What this says honestly: round time tracks the failure
mix (403 retries, network errors, retry-pass work) at least as much as the stagger, and the
"about 40% slower" figure came from comparing a single 358.5s round against a 226-250s
sample. The revert still stands (Main's decision: the slower setting bought nothing it could
prove, and it is not worth the risk), but the honest record is that this test did not
establish causation in either direction. A clean test would need several rounds per setting
with a comparable failure mix, which the day did not offer.

## Breaker and 403 (2026-12-18 09:10Z, Main's order)

The round at 09:05:23Z published 159 of 397 (`partial_breaker`) with the circuit breaker
tripped: 28 sources answered 403, elapsed 240.4s, the fetch budget was never hit, and the
network retry pass never started (stopped=skipped_breaker with 783s left).

**Correction to what I first reported:** I told Main the breaker fired "after a run of
403s". Reading the code, that was wrong. `breaker_signal()` already returns False for an
HTTPError 403 - the streak counts connection refused/reset, timeouts, 415 and 5xx, and
never a 403. So the 403 wall did not trip the breaker, and the change Main approved (take
403 out of the breaker streak) was already true in the code. I stated a cause I had not
verified; the honest state is that the trip is unexplained.

What is now true in the code (commit below), all measurement, no behaviour change except
making the 403 exclusion explicit:

- `breaker_signal()` returns False for any `HTTP Error 403`, with Main's order in the
  comment. 415 and 5xx keep counting exactly as before, and real timeouts and connection
  failures still trip the breaker.
- The breaker remembers the hosts and the error class that tripped it, and logs them:
  "circuit breaker hosts: <host> <- <error>; ...". Until now a trip could not be explained
  after the fact - the guard-status file said only "circuit breaker fired".
- guard-status gains `last_breaker` {fired, count, pauses, paused_s, hosts[]} and the http
  wall now also records `5xx` and `415` ids, because both feed the breaker and neither was
  visible anywhere before.

The honest line is untouched: a round that publishes 159 says 159.
