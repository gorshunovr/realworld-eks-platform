# Infrastructure

`bootstrap/` (applied once, see its README) holds what outlives an environment. Each environment is four layers with their own state; code is in `modules/`, inputs in `live/<env>/<layer>`.

| Layer | Contents |
|---|---|
| `network` | VPC over 3 zones, NAT, S3 endpoint, flow logs |
| `cluster` | EKS, managed node group, add-ons, Karpenter IAM and queue, Pod Identity roles, Loki, backup and incidents buckets, volume snapshots, certificate |
| `data` | RDS PostgreSQL, ElastiCache Valkey, Secrets Manager |
| `argocd` | ArgoCD, the root app, the cluster secret GitOps reads |

## Build and destroy

Once per account, for Spot nodes: `aws iam create-service-linked-role --aws-service-name spot.amazonaws.com` (an "already exists" error is fine).

As `rwp-deployer`, from the repository root:

```sh
export TF_VAR_operator_cidrs='["<your-ip>/32"]'
infra/env.sh staging apply     # network, cluster, data, argocd
infra/env.sh staging destroy
```

Terraform asks for approval layer by layer. `plan` works only for layers whose predecessors are applied.

`destroy` first removes what Kubernetes created outside Terraform, in this order: the ArgoCD root app, then `rwp-<env>` and its children (waiting for the load balancer and DNS records), volume claims, Karpenter nodes. Then it destroys `argocd`, `data`, `cluster`, `network`. Don't destroy `cluster` by hand before that: load balancers, instances and volumes would be left behind and block the VPC.

`prod`: set `deletion_protection = false` in `live/prod/data` and apply before destroying. Non-empty buckets also stop the destroy, on purpose.

Staging destroy still leaves a final database snapshot (`rwp-staging-db-final-*`). The **Staging** workflow keeps the newest two; after a destroy from a laptop, delete old ones by hand.

## Secrets

Passwords are generated as ephemeral values and written with write-only arguments, so they are not in state. Set a higher `secret_version` in `live/<env>/data` to replace all of them; restart the pods and run `api migrate` afterwards. If a `data` apply creates the cache but fails to write `rwp/<env>/valkey`, raise it and apply again.

## Add an environment

1. Add `rwp-<env>-*` to `env_iam` in `bootstrap/iam.tf` and apply bootstrap.
2. Copy `live/staging` to `live/<env>`; change `env`, the state `key`s, the `Environment` tag, the CIDR, the hostname and the sizes.
3. Add `infra-<env>` to the apply role's subjects if CI should apply it.
