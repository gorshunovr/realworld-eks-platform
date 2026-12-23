# Interface contract

Every agent codes against this file. Changing it needs the coordinator. If something here can't work, stop and report it; don't invent an alternative.

## Names
| Thing | Value |
|---|---|
| Environments | `staging` (on demand), `prod` (always on) |
| Prefix for all AWS names | `rwp-<env>-`; the EKS cluster is `rwp-<env>` |
| Region | `us-east-1`; an organization policy blocks the others, AWS Backup and Budgets |
| VPC CIDR | staging `10.10.0.0/16`, prod `10.20.0.0/16`, 3 zones |
| Tags | `Project=realworld-eks-platform`, `Environment=<env>`, `ManagedBy=terraform`, `Layer=<layer>` |
| Hostnames | prod `<domain>`, staging `staging.<domain>`, Grafana `grafana.<host>`; ArgoCD has no public address |
| Domain | an input everywhere; its default is set only in `infra/bootstrap` and `infra/live` |

The company this was built for is never named in code, docs, tags or commits. Never commit account IDs, IP addresses or secrets.

## Versions
EKS 1.36, amd64 only: the organization policy allows only `t2`, `t3` and `t3a` instances up to `medium`, which rules out Graviton. Terraform 1.17, AWS provider 6.75, modules `vpc` 6.9 and `eks` 21.31. PostgreSQL 17, Valkey 8. Helm charts are pinned to an exact version; GitHub Actions are pinned to a commit SHA.

## Terraform
- State: bucket `rwp-tfstate-7k3q9d`, key `<env>/<layer>.tfstate`, S3 native locking.
- Layers, in order: `network`, `cluster`, `data`, `argocd`. Code is in `infra/modules/<name>`; `infra/live/<env>/<layer>` holds only inputs, backend and provider.
- Every IAM role is named `rwp-<env>-*` and sets the permissions boundary `rwp-boundary`; otherwise AWS refuses to create it.
- Outputs that other layers read: `network`: `vpc_id`, `private_subnet_ids`, `database_subnet_ids`, `vpc_cidr`. `cluster`: `cluster_name`, `cluster_endpoint`, `cluster_ca`, `node_security_group_id`.
- Pods get AWS access through EKS Pod Identity associations, all created in `cluster`:

| Namespace / service account | Role suffix | Access |
|---|---|---|
| `kube-system/aws-load-balancer-controller` | `lbc` | upstream policy |
| `kube-system/karpenter` | `karpenter` | module policy |
| `kube-system/ebs-csi-controller-sa` | `ebs-csi` | AWS managed policy |
| `external-dns/external-dns` | `external-dns` | records in our zone only |
| `external-secrets/external-secrets` | `external-secrets` | read `rwp/<env>/*` and the RDS master secret |
| `monitoring/loki` | `loki` | bucket `rwp-<env>-loki-<suffix>` |
| `monitoring/grafana` | `grafana` | read CloudWatch |
| `app/db-backup` | `db-backup` | write bucket `rwp-<env>-backup-<suffix>` |
| `app/db-restore` | `db-restore` | list that bucket; read `postgres/`, `pre-restore/`; write `pre-restore/`, `ops/` |
| `kyverno/kyverno-admission-controller` | `kyverno` | pull from ECR `rwp/*`, to check image signatures |
| `monitoring/alert-bridge` | `alert-bridge` | `PutObject` to bucket `rwp-<env>-incidents-<suffix>` |

- Other roles made in `cluster`: `rwp-<env>-dlm` (Data Lifecycle Manager: daily snapshots, 7 kept, of volumes tagged `rwp-snapshot=rwp-<env>`, which StorageClass `gp3-snapshot` sets) and `rwp-<env>-incident-reader` (GitHub OIDC, only the `agent` environment; `GetObject` on `bundles/*`, `PutObject` on `runs/*` and `records/*` of the incidents bucket).
- The incidents bucket: `bundles/` redacted evidence (30 days); `index/` names and firing or resolved, the only thing in this bucket that `rwp-ci-plan` may read (30 days); `runs/<env>/<issue>/<run id>/` agent traces (90 days); `records/<env>/` incident records (365 days).

- Secrets are generated with ephemeral values and write-only arguments, so they never reach state:

| Secrets Manager name | JSON keys |
|---|---|
| `rwp/<env>/db-app` | `host`, `port`, `dbname`, `username`, `password` |
| `rwp/<env>/db-master` | `host`, `port`, `dbname`, `secret_arn` (points to the secret RDS manages) |
| `rwp/<env>/valkey` | `addr`, `password` |
| `rwp/<env>/jwt` | `secret` |
| `rwp/<env>/grafana` | `username`, `password` |
| `rwp/<env>/grafana-viewer` | `username`, `password`, read-only |

- Sizes: staging has 1 NAT, 3 `t3a.medium` nodes, single-AZ `db.t4g.micro`, 1 cache node. Prod has 3 NATs, 4 `t3a.medium` nodes, Multi-AZ `db.t4g.small`, 2 cache nodes. Karpenter: `t3a.medium` or `t3.medium`, Spot first, at most 16 vCPU.
- `cluster` creates one DNS-validated ACM certificate for `<host>` and `grafana.<host>`; the load balancer controller finds it by host name.
- Discovery tags: public subnets `kubernetes.io/role/elb=1`; private subnets and only the node security group `karpenter.sh/discovery=rwp-<env>`. The Karpenter node role has an EKS access entry.
- EKS add-ons: VPC CNI with network policy enabled, CoreDNS, kube-proxy, Pod Identity agent, EBS CSI, metrics-server.
- The EKS API is limited to `operator_cidrs`, passed in at run time and never committed.

## Terraform to GitOps
The `argocd` layer installs ArgoCD in namespace `argocd`, one root app that syncs `gitops/bootstrap` automatically, and the in-cluster ArgoCD cluster secret. That secret has the label `environment` and the annotations `region`, `account_id`, `vpc_id`, `cluster_name`, `domain`, `host`, `loki_bucket`, `backup_bucket`, `incidents_bucket`, `karpenter_node_role`, `karpenter_queue`, `db_master_secret_arn` (the secret RDS manages; External Secrets can't follow a reference stored inside another secret). ApplicationSets read these; nothing else crosses the line.

## App
| Item | Value |
|---|---|
| Namespace `app`, services | `api` port 8080, `frontend` port 8080 |
| Routes on one host | `/api` to `api`, everything else to `frontend` |
| Health | `GET /healthz` (process up), `GET /readyz` (database reachable; a cache outage must not fail it) |
| Metrics | port 9090 `/metrics`: `http_requests_total{method,route,status}`, `http_request_duration_seconds`, `cache_requests_total{result}`, Go and DB pool defaults |
| Logs | JSON on stdout: `time`, `level`, `msg`, `request_id` (from `X-Amzn-Trace-Id`), `route`, `status`, `duration_ms`; no bodies or tokens |
| Settings | `PORT`, `METRICS_PORT`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSLMODE`, `VALKEY_ADDR`, `VALKEY_PASSWORD`, `VALKEY_TLS`, `JWT_SECRET` (startup fails if it is missing) |
| Commands | `api serve`, `api migrate` (idempotent; runs before each sync and creates the app's database user from `APP_DB_USER` and `APP_DB_PASSWORD`, with read access to all tables and sequences, which the backup needs) |
| Containers | non-root, read-only root filesystem, no shell in the API image; the entrypoint is `api`; UID 65532 for the API, 101 for the frontend; only `/tmp` is writable |
| Images | ECR `rwp/api`, `rwp/frontend`; tag is the git SHA; deployed by digest |

## Delivery
- The digest lives in `gitops/apps/<app>/envs/<env>.yaml` under `image.digest`. CI writes staging with a deploy key; prod changes only through a promotion pull request.
- Helm chart versions live per environment in `gitops/platform/versions/<env>.yaml`; Renovate raises staging, the promotion copies it to prod.
- `staging-verify.yml` first waits for `index/status/staging.json` (written by the alert bridge every minute: ArgoCD application names, sync, health, revision) to show the commit rolled out and healthy.
- `staging.yml` builds and removes staging: by hand, or `auto` from `timer.yml` (only when `.github/scripts/timer.py` finds a reason) by the rules in `.github/scripts/staging.py`. The state is the bot's issue labelled `staging`, read with `staging.py up`; the variable `STAGING_UP` is only for an operator who builds it from a laptop. Role `rwp-ci-staging` (variable `ROLE_STAGING`), environment `staging-lifecycle`; prod is denied to it.
- `promote.yml` (from `timer.yml` when `timer.py` finds a reason, and by hand) follows `.github/scripts/promote_gate.py`. Started by the timer it needs: verified, soaked, no incident, no agent rollback since the last promotion by hand, and only Renovate changes unless `AUTO_PROMOTE` is `true`.
- Repository variables: listed with their meaning in `.github/SETUP.md`. Repository secret: `AWS_ACCOUNT_ID`, which only hides the account ID in logs. GitHub environments: `infra-staging`, `infra-prod`, `infra-approval`, `staging-lifecycle`, `release`, `agent`, `coder`, `timer`.
- Two agents. On-call (environment `agent`): reads evidence, picks from the menu, writes no code; `agent:build` on an incident is refused. Coding (mode `build`, environment `coder`, role `rwp-<env>-trace-writer`: `PutObject` on `runs/*` only): no bundles, no on-call text. After a rollback `incidents.yml` opens one `code-task` issue per incident from checked values (`handoff.py`). Its pull request merges itself through `merge_gate.py` (path allow-list, five checks, the pushed commit), then `build.yml` is dispatched.
- `infra.yml` applies `network`, `cluster`, `data` after a merge: a plan that `.github/scripts/infra_classify.py` calls SAFE (allow-list, deny by default) applies alone in `infra-<env>`, anything else after the owner approves in `infra-approval`. Plans never leave their job.
- Required checks: `app`, `frontend`, `terraform`, `gitops`, `security`.
- `incidents.yml` (every 10 minutes) keeps one open issue per environment (alert, severity, runbook, bundle key, nothing else), closes it when the alerts stop, and starts `agent.yml` for critical ones and for the warnings about api or frontend listed in `.github/scripts/agent-policy.json`. Its job `uptime` checks prod from outside.
- `agent.yml` runs only when repository variable `AGENT_ENABLED` is `true`, started by `incidents.yml` or by the owner (label `agent:plan` or `agent:build`, or a comment). Environment `agent` holds `ANTHROPIC_API_KEY`; results are pushed with `release`'s `DEPLOY_KEY`. A proposal never changes `.github/`, `.claude/`, `agents/`, `AGENTS.md` or `infra/`.
- Alone, in the environments of repository variable `AGENT_ACT_ENVS`, the agent may commit to `main`: `image.digest` back to an earlier release, `restartedAt`, or a higher `autoscaling.min` for `api`, one key of one `gitops/apps/<app>/envs/<env>.yaml` per commit, with `Agent-*` trailers. Such a commit keeps a `Source` trailer only for restart and scale, so a rolled-back staging is never promotable.
- Backup and restore only for issues the owner opened, never for incidents (`.github/scripts/operations.py`): the model names one as JSON, `agent.yml` commits `gitops/apps/api/operations/<env>.yaml`, the api chart runs a Job, the workflow reads its report `ops/<id>.json` from the backup bucket and empties the file. The Job's account for restores is `app/db-restore` (table above). `rwp-ci-plan` may read `ops/*`. Restores need the variable `RESTORE_ENVS`.

## App guide
`agents/APP.md` is the upstream guide, kept as it was. The app agent updates the parts this project changes (SQLite to PostgreSQL, the JWT secret, start and migrate commands) in the same pull request as the code.
