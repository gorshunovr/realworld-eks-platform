# Volume filling

**Alerts:** `VolumeAlmostFull` (critical, under 5 % free), `VolumeFilling` (warning, under 15 %)

**Meaning:** a disk used by a pod is nearly full. Today the only one is Prometheus. The database is not covered: see *RDS free storage*.

## First checks
1. Dashboard *Cluster*: *Volumes used*. Slow growth or a jump?
2. `kubectl get pvc -A`
3. `kubectl -n monitoring logs prometheus-kps-prometheus-0 -c prometheus --tail=50`

## Likely causes and fixes
| Sign | Do |
|---|---|
| Slow growth | Lower `retention` or `retentionSize` in `gitops/platform/values.yaml`. |
| A jump | A new target or label adds many series. Remove it. |
| More space is really needed | Edit the size of the PVC with `kubectl -n monitoring edit pvc <name>`, then set the same size in git. EBS volumes grow but never shrink. |

**Escalate** when Prometheus has stopped: there are no alerts until it is back.
