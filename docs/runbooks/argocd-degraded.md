# ArgoCD application degraded

**Alert:** `ArgoCDAppDegraded` (warning)

**Meaning:** something ArgoCD manages is unhealthy for 10 minutes. The old version often still serves.

## First checks
1. `kubectl -n argocd get applications`
2. What is unhealthy:
   ```
   kubectl -n argocd get application <name> -o json |
     jq -r '.status.resources[] | select((.health.status // "Healthy") != "Healthy") | "\(.kind)/\(.name) \(.health.message // "")"'
   ```
3. `kubectl -n argocd get application <name> -o jsonpath='{.status.operationState.message}'`

## Likely causes and fixes
| Sign | Do |
|---|---|
| `Rollout/api` aborted | The canary failed its checks and stable still serves. Read *Canary vs stable*, then fix or revert. |
| `api-migrate` failed | `kubectl -n app logs job/api-migrate`. The new version was not released. |
| A webhook refused the object | The message names it. Check that controller's pods. |
| `rwp-<env>` degraded | A child is. Find it in step 1; later waves wait for it. |

**Escalate** when sync itself is broken for every application: check `kubectl -n argocd get pods`.
