# API availability

**Alerts:** `APIAvailabilityBurnFast` (critical), `APIAvailabilityBurnSlow` (warning)

**Meaning:** too many 5xx answers for the 99.5 % target. Fast: the monthly budget would be gone in about two days. Slow: it is leaking.

## First checks
1. Dashboard *Service (API)*: *5xx/s by route*. One route points to code, all routes to a dependency.
2. Same dashboard: *Canary vs stable: 5xx ratio*, and `kubectl -n app get rollout api`. Is a release running?
3. *API errors and warnings*, or `kubectl -n app logs -l app.kubernetes.io/name=api --since=15m --tail=200 | grep -i error`.

## Likely causes and fixes
| Sign | Do |
|---|---|
| Errors began with a release | Revert the digest commit. A bad canary normally aborts by itself. |
| Database errors, *RDS connections* or *DB pool waits* high | Dashboard *Data tier*. Look for low CPU credits, full storage or an RDS event. |
| Database authentication errors | `kubectl -n app get externalsecret`: is `db-app` synced? |
| *ALB 5xx* high, API 5xx normal | The load balancer has no healthy target: [api-down](api-down.md). |

A Valkey outage alone should not cause 5xx: the API falls back to the database and gets slower.

**Escalate** when the database is unavailable and RDS shows no recovery in 10 minutes. Consider a point-in-time restore: [backup](backup.md).
