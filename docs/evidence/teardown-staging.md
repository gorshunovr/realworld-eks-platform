# Staging teardown, 23 December 2026

The first teardown, with `infra/env.sh staging destroy`, removed the whole environment, but only at the third start. The first two stopped with a timeout before Terraform had deleted anything.

| Start (UTC) | Result | Cause | Fix |
|---|---|---|---|
| 08:01 | Timeout after 22 min | `api` and `frontend` kept syncing into the deleted `app` namespace, and ArgoCD does not delete an app during a sync | Automatic sync is turned off for every app first |
| 08:25 | Timeout after 21 min | The Prometheus operator was removed before it had released its Prometheus and Alertmanager objects | These objects are deleted while the operator still runs |
| 08:50 | Done in 22 min | | |

The two stuck syncs were stopped, and the two objects released, by hand.

## The corrected script, from start to end

The same day, 14:52 to 15:18 UTC, on a complete environment that GitHub had built: **Actions > Staging > down**, started by the owner ([run](https://github.com/gorshunovr/realworld-eks-platform/actions/runs/51361271308)). It succeeded at the first start, with no manual step.

| Step | Finished (UTC) |
|---|---|
| Ten attempts to reach production, all refused by AWS | 14:53 |
| Applications and disks removed; `argocd`, 3 resources | 15:01 |
| `data`, 22 resources | 15:05 |
| `cluster`, 134 resources | 15:16 |
| `network`, 36 resources | 15:17 |

Afterwards AWS listed no staging cluster, server, load balancer, unattached volume, database, cache, network, address, bucket, secret, log group or DNS record. The last two final database snapshots stay on purpose. Production answered with 200.

## After the first teardown

- Terraform destroyed 193 resources: 3 `argocd`, 22 `data`, 132 `cluster`, 36 `network`.
- AWS lists no staging cluster, server, load balancer, volume, database, cache, bucket, secret, log group, address or DNS record.
- The final database snapshot is kept on purpose.
- Production answered with 200 at every check, and all 23 ArgoCD applications were healthy.
