# Staging teardown, 23 December 2026

`infra/env.sh staging destroy` removed the whole environment, but only at the third start. The first two stopped with a timeout before Terraform had deleted anything.

| Start (UTC) | Result | Cause | Fix |
|---|---|---|---|
| 08:01 | Timeout after 22 min | `api` and `frontend` kept syncing into the deleted `app` namespace, and ArgoCD does not delete an app during a sync | Automatic sync is turned off for every app first |
| 08:25 | Timeout after 21 min | The Prometheus operator was removed before it had released its Prometheus and Alertmanager objects | These objects are deleted while the operator still runs |
| 08:50 | Done in 22 min | | |

The two stuck syncs were stopped, and the two objects released, by hand. The corrected script has not yet run from start to end on a complete environment.

## Afterwards

- Terraform destroyed 193 resources: 3 `argocd`, 22 `data`, 132 `cluster`, 36 `network`.
- AWS lists no staging cluster, server, load balancer, volume, database, cache, bucket, secret, log group, address or DNS record.
- The final database snapshot is kept on purpose.
- Production answered with 200 at every check, and all 23 ArgoCD applications were healthy.
