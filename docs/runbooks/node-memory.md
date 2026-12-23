# Node memory

**Alerts:** `NodeMemoryPressure` (critical), `NodeMemoryLow` (warning, under 8 % free)

**Meaning:** a node runs out of memory. Under pressure Kubernetes evicts pods. Nodes have only 4 GiB.

## First checks
1. Dashboard *Cluster*: *Node memory available*, *Pod memory, top 10*.
2. `kubectl top nodes`, then `kubectl top pods -A --sort-by=memory | head -15`
3. `kubectl get pods -A --field-selector=status.phase=Failed`: anything evicted?

## Likely causes and fixes
| Sign | Do |
|---|---|
| One pod grows without end | A leak. Revert its last change; delete the pod to win time, its controller makes a new one. |
| All pods normal, node full | Requests are lower than real use. Raise them in git so that Karpenter adds a node. |
| Prometheus is the largest | Too many series. Drop a scrape target or shorten the retention. |

To move work off a node: `kubectl cordon <node>`, then `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data`.

**Escalate** when several nodes are affected and Karpenter adds none: the organization allows only small instance types.
