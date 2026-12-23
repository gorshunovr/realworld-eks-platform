# API latency

**Alerts:** `APILatencyBurnFast` (critical), `APILatencyBurnSlow` (warning)

**Meaning:** too many requests are slow. The target is 95 % under 300 ms; the alert measures 250 ms, the nearest histogram bucket.

## First checks
1. Dashboard *Service (API)*: *p95 by route*, *Cache hit ratio*, *DB pool waits*.
2. Dashboard *Data tier*: *RDS CPU*, *RDS CPU credits*, *RDS latency*, *Valkey latency*.
3. `kubectl -n app get hpa api` and `kubectl -n app top pods`: at the maximum number of replicas?

## Likely causes and fixes
| Sign | Do |
|---|---|
| Cache hit ratio dropped | Valkey down or evicting: *Valkey evictions* and *Valkey memory used*. |
| CPU credits near zero | The burstable database is throttled. Reduce load or raise the instance class in Terraform. |
| Replicas at the maximum | Raise `autoscaling.max` in `gitops/apps/api`. Check that new pods are not pending. |
| Slow since a release | Revert the digest commit. |

**Escalate** when the database is the limit and a larger class is needed: that is a cost decision.
