# Target down

**Alert:** `TargetDown` (warning)

**Meaning:** Prometheus cannot scrape something. The thing may work, but its other alerts are now blind.

## First checks
1. The alert names the job and the namespace. `kubectl -n <namespace> get pods`
2. The error: `kubectl -n monitoring port-forward svc/prometheus-operated 9090`, then `http://localhost:9090/targets`
3. Dashboard *Cluster*: did a node go away at that time?

## Likely causes and fixes
| Sign | Do |
|---|---|
| `connection refused` | The pod is not ready or the port changed. |
| `context deadline exceeded` | Usually a NetworkPolicy. In `app`, port 9090 is open only to `monitoring`. |
| Only one node's targets | The node: [node-memory](node-memory.md) |

**Escalate** when many targets fail at once: suspect cluster networking or DNS (`kubectl -n kube-system get pods -l k8s-app=kube-dns`).
