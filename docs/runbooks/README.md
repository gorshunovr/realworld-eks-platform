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
The alert bridge saves redacted evidence in a private bucket, and `incidents.yml` opens an issue within about 10 minutes. The issue names the bundle; read it with `aws s3 cp s3://<incidents bucket>/<bundle> -`. The owner may label the issue `agent:plan` or `agent:build` to get a proposal from the agent. A person always merges.

Known gap: nobody is paged. Alerts reach Grafana and GitHub issues only.
