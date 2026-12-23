# API down

**Alert:** `APIDown` (critical)

**Meaning:** Prometheus gets metrics from no API pod for 5 minutes. Users probably see errors, but check: only the metrics path may be broken.

## First checks
1. `curl -i https://<host>/api/tags`. If it answers 200, go to [target-down](target-down.md).
2. `kubectl -n app get rollout,pods -l app.kubernetes.io/name=api`
3. `kubectl -n app describe pods -l app.kubernetes.io/name=api | tail -30`, and `kubectl -n app get events --sort-by=.lastTimestamp | tail -20`

## Likely causes and fixes
| Sign | Do |
|---|---|
| No pods; the event names a policy | The image is unsigned or has no digest. Deploy an image built by `build.yml`. |
| `Pending` | No room: `kubectl get nodeclaims`, then Karpenter's log in `kube-system`. |
| `CrashLoopBackOff` | [pod-crashlooping](pod-crashlooping.md) |
| Running, not Ready | `/readyz` fails: the database is not reachable. Dashboard *Data tier*. |
| Rollout `InvalidSpec` | It names what is missing, for example the Ingress. |

**Escalate** when a revert does not bring pods back within 15 minutes.
