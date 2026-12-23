# Canary drill: staging, 23 December 2026

A release that works but is slow: every article request takes 0.7 s longer. It passes the tests, because nothing in it is wrong. The question was whether the canary notices.

**Result:** it did. The release got 10% of the traffic for about three minutes and was withdrawn without a person or an agent.

| Time (UTC) | What happened |
|---|---|
| 06:47 | The slow change is merged; all checks pass |
| 06:51:35 | The rollout starts; load test running with 10 virtual users |
| 06:51:36 | 10% of traffic goes to the new version |
| 06:54:32 | The analysis fails; the rollout aborts and all traffic returns to the old version |

| Measured on the canary | Values | Limit |
|---|---|---|
| p95 latency | no data yet, 0.973 s, 0.973 s | 0.5 s |
| Error rate | no data yet, 0, 0 | 1% |

## What it also showed

- **A canary without traffic proves nothing.** The release before this one passed with empty measurements, because nobody was using staging. An empty result counts as a pass; otherwise nothing could be released at night. Staging therefore gets a load test after each release.
- **The abort itself cost a few requests.** In the minute of the abort the load balancer answered 15 requests with 503, of about 4,900 during the drill: for a moment it still sent traffic to a group whose pods were gone. Argo Rollouts has a "ping-pong" mode meant to avoid this. It is listed in the [known gaps](../known-gaps.md).
