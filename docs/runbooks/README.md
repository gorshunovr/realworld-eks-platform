# Runbooks

## At 3am
1. **Is it real?** Open `https://<host>/` and `https://<host>/api/tags`.
2. **How big?** Grafana (`https://grafana.<host>`), dashboard *Service (API)*: requests, 5xx ratio, p95.
3. **What changed?** `git log --oneline -10 origin/main -- gitops`. Most incidents follow a change.
4. **A change did it?** Revert it (below) before looking for the cause.
5. **Nothing changed?** Dashboard *Data tier*, then *Cluster*, then the page for the alert.

The host is `incode-exercise.gorshunov.net` for prod and `staging.incode-exercise.gorshunov.net` for staging.

## Access
```
aws eks update-kubeconfig --name rwp-<env> --region us-east-1   # as rwp-deployer, from an allowed address
kubectl -n argocd get applications                              # anything not Synced and Healthy?
kubectl -n app get rollout,pods,ingress
```
`error: You must be logged in` or a timeout usually means that your address is not in `operator_cidrs`.

## Revert
Revert the commit through a pull request. ArgoCD undoes changes made by hand in the cluster, so a manual fix does not last. For a release, revert the digest commit in `gitops/apps/<app>/envs/<env>.yaml`. Database migrations are not reverted: check that the older version works with the current schema.

## Alerts
| Alert | Severity | Page |
|---|---|---|
| APIAvailabilityBurnFast, APIAvailabilityBurnSlow | critical, warning | [api-availability](api-availability.md) |
| APILatencyBurnFast, APILatencyBurnSlow | critical, warning | [api-latency](api-latency.md) |
| APIDown | critical | [api-down](api-down.md) |
| PodCrashLooping | warning | [pod-crashlooping](pod-crashlooping.md) |
| NodeMemoryPressure, NodeMemoryLow | critical, warning | [node-memory](node-memory.md) |
| VolumeAlmostFull, VolumeFilling | critical, warning | [volume-filling](volume-filling.md) |
| ArgoCDAppDegraded | warning | [argocd-degraded](argocd-degraded.md) |
| BackupMissing, BackupJobFailed | critical, warning | [backup](backup.md) |
| CertificateExpiring | warning | [certificate](certificate.md) |
| TargetDown | warning | [target-down](target-down.md) |

Critical means act now. Warning means today.

## From alert to fix
The alert bridge saves redacted evidence in a private bucket. `incidents.yml` (about every 10 minutes) keeps **one open issue per environment**; further alerts join it as comments. An incident closed within the last 24 hours is reopened for a new alert. Each names its bundle; read it with `aws s3 cp s3://<incidents bucket>/<bundle> -`. When all its alerts stop, the issue is closed.

## What the agent does alone
The agent starts by itself for critical alerts, for slow budget burn, and for api or frontend crash looping or degraded. In the environments listed in the repository variable `AGENT_ACT_ENVS` it may, without asking, do one of these per run:

| Action | What it changes in `gitops/apps/<app>/envs/<env>.yaml` |
|---|---|
| Roll back api or frontend | `image.digest` to the release before. Refused if the database code differs. |
| Restart api or frontend | `restartedAt` (api goes through the canary again) |
| Add api pods | `autoscaling.min`, up only, at most 6 |

Elsewhere it only comments a plan. It never repeats the same action in an incident. When it has nothing left to try it adds `needs-human`, assigns the owner and waits **until the owner comments**. After each action it waits 12 minutes. The limits are in `.github/scripts/agent-policy.json`.

**It cannot loop.** Every action can happen once per incident: each older release, one restart per release, each higher pod minimum. An alert that comes back within 24 hours reopens the same incident with the same history. Its own comments and labels start nothing.

**Stop it:** set the repository variable `AGENT_ENABLED` to anything but `true`, or cancel the run.

**After a rollback** the bad change is still on `main`, and the next build deploys it to staging again. The coding agent gets [a task to fix it](../../.github/SETUP.md#two-agents); if its fix does not merge, revert the change. A rollback in prod also marks staging as not verified, so `promote.yml` refuses until a new build passes. Close any promotion pull request that is already open.

## Asking the agent
Only the owner can. Label an issue you opened `agent:plan` or `agent:build`; comment on it to continue. On an incident a comment is enough, and `agent:build` is refused: the on-call agent writes no code. Text by anyone else never reaches the model, and an agent label added by anyone else is removed. What `agent:build` proposes merges by itself if `.github/scripts/merge_gate.py` allows every changed file and all checks pass; otherwise it waits for you.

## Traces and records
In the incidents bucket: `runs/<env>/<issue>/<run id>/` holds the full agent trace (90 days), `records/<env>/<date>-issue-<n>.md` the incident record (365 days), written when the incident is resolved or handed over.

Known gap: nobody is paged. A handover assigns and mentions the owner in the issue, no more.
