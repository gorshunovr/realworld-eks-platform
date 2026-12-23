# Pod crash looping

**Alert:** `PodCrashLooping` (warning)

**Meaning:** a container keeps exiting and Kubernetes waits longer before each restart. The alert names the pod.

## First checks
1. `kubectl -n <namespace> logs <pod> --previous --all-containers --tail=50`
2. `kubectl -n <namespace> describe pod <pod>`: *Last State*, reason and exit code.
3. Dashboard *Cluster*: *Restarts in 1h*. One pod, or many?

## Likely causes and fixes
| Sign | Do |
|---|---|
| Exit code 137, `OOMKilled` | Raise the memory limit in git, or revert if a release caused it. |
| A missing setting or secret | `kubectl -n <namespace> get externalsecret`. Not synced: read its status. |
| Refused connection at start | Check the dependency and the NetworkPolicy. |
| Many pods on one node | [node-memory](node-memory.md) |

**Escalate** when the pod belongs to the platform (`kube-system`, `kyverno`, `argocd`): new pods in `app` may be blocked too.
