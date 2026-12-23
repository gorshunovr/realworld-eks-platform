# RealWorld on EKS

A continuous delivery platform for a full-stack web application on AWS. The application is a fork of the [RealWorld Go/Gin backend](https://github.com/gothinkster/golang-gin-realworld-example-app) with an Angular frontend; the work here is everything around it: infrastructure, delivery, security, observability, and an on-call agent with narrow powers.

**Most of this repository was written by AI agents**, directed and approved by a person. [How that was organized](docs/how-agents-built-this.md) is part of the submission.

| | |
|---|---|
| Production | always on; the address and a Grafana login are sent with the submission |
| Staging | built when needed, then destroyed |
| Evidence | [`docs/evidence/`](docs/evidence/): production build and checks, staging teardown, restore test, incident and canary drills, image admission, a change from issue to production |

## Architecture

```mermaid
flowchart TB
  user([Browser]) -->|HTTPS| alb[Application Load Balancer]
  subgraph vpc["VPC, 3 availability zones"]
    subgraph public[Public subnets]
      alb
      nat[NAT gateways]
    end
    subgraph private["Private subnets: EKS"]
      fe["frontend<br/>nginx, static files"]
      api["api<br/>Go, canary releases"]
      platform["platform<br/>ArgoCD, Karpenter, Kyverno,<br/>Prometheus, Loki, Grafana"]
    end
    subgraph isolated["Database subnets: no internet route"]
      rds[("RDS PostgreSQL<br/>Multi-AZ")]
      valkey[("ElastiCache Valkey")]
    end
  end
  alb -->|/| fe
  alb -->|/api| api
  api --> rds
  api --> valkey
  private --> nat --> aws["AWS APIs: ECR, Secrets Manager, CloudWatch"]
  private -->|gateway endpoint| s3[("S3: logs, dumps, incident evidence")]
```

The tiers are separated by subnets, security groups and Kubernetes network policies: the load balancer reaches only the pods, only `api` reaches the database and the cache, and the database subnets have no route to the internet.

### From commit to production

```mermaid
flowchart LR
  pr[Pull request] -->|5 required checks| main
  main --> build["Build, scan,<br/>push, sign"]
  build -->|commits the image digest| git[(Git)]
  git -->|ArgoCD pulls| staging[Staging canary]
  staging --> verify["Browser test<br/>+ k6 against baseline"]
  verify -->|status staging-verified| promote[Promotion pull request]
  promote -->|ArgoCD pulls| prod[Production canary]
  prod -.->|errors or latency too high| abort[Automatic abort]
```

CI has no access to the production cluster. It changes Git, and ArgoCD inside each cluster pulls. Only the workflow that builds and removes staging reaches the staging cluster. An image runs only if this repository's build workflow on `main` signed it.

## Requirements and where to find them

| Requirement | Solution | Where |
|---|---|---|
| Tiers | frontend, API, database, cache, each isolated | `gitops/apps`, `infra/modules/data` |
| Terraform | 4 layers per environment, remote state with native S3 locking | `infra/` |
| Managed services | EKS, RDS, ElastiCache, S3, ECR, Secrets Manager, ACM, Route 53, CloudWatch | `infra/modules` |
| CI/CD | tests, scans, signed images, GitOps, canary, promotion | `.github/workflows`, `gitops/` |
| Performance regression | k6 on staging compared with a stored baseline (warns only); canary aborts on latency | `tests/perf`, `gitops/apps/api/templates/analysis.yaml` |
| Daily backups | RDS automated backups with point-in-time recovery, daily dump to S3, daily volume snapshots | `infra/modules`, [`docs/runbooks/backup.md`](docs/runbooks/backup.md) |
| Central logging | Alloy to Loki on S3; AWS service logs in CloudWatch, both in Grafana | `gitops/platform/monitoring` |
| Observability | Prometheus, Alertmanager, Grafana dashboards for the service, the data tier and the cluster | `gitops/platform/monitoring` |

## Setup

**Try the application locally** (Docker or Podman): `docker compose up --build`, then open <http://127.0.0.1:8080>.

**Build it in an AWS account.** You need Terraform 1.17, the AWS CLI, `kubectl`, `jq` and a DNS zone you can delegate.

1. **Once per account:** apply [`infra/bootstrap`](infra/bootstrap/README.md) (state bucket, DNS zone, image repositories, IAM entry points) and delegate the domain to the name servers it prints. First change the names to your own: see [taking it over](docs/how-to-use.md#taking-it-over). Also create the [Spot service-linked role](infra/README.md#build-and-destroy).
2. **Once per repository:** set the variables, secrets, environments and branch rules listed in [`.github/SETUP.md`](.github/SETUP.md).
3. **Per environment:**
   ```sh
   export TF_VAR_operator_cidrs='["<your-ip>/32"]'
   infra/env.sh staging apply    # network, cluster, data, argocd
   ```
   The last layer installs ArgoCD, which then installs everything in `gitops/` by itself. In GitHub, **Actions → Staging → up** does the same for staging.
4. **Release:** a merge to `main` that touches the application builds images. Staging starts if it is down and runs the tests. With `AUTO_PROMOTE` set to `true`, the release goes to production by itself an hour later. [How to work with this repository](docs/how-to-use.md) explains every way in.
5. **Remove it:** `infra/env.sh staging destroy`. It lets the controllers delete their load balancers, volumes and nodes before Terraform deletes the cluster. Production also has deletion protection.

ArgoCD has no public address: `kubectl -n argocd port-forward svc/argocd-server 8443:443`.

## Design decisions

The longer reasoning is in [`docs/decisions.md`](docs/decisions.md). In short:

| Decision | Why | Price |
|---|---|---|
| Two environments, one account, separate VPC, cluster and state | A mistake in staging can't reach production's network or state | Shared account limits; separate accounts would be better |
| Four small Terraform states per environment | Small blast radius, fast plans | Layers must be applied in order |
| EKS Pod Identity instead of IRSA | Same least privilege per pod, no OIDC provider per cluster, trust policies don't name clusters | EKS only |
| ArgoCD pulls; CI never touches the production cluster | No credentials for it outside the cluster; Git is the record of what runs | CI must learn the result indirectly |
| Staging exists only while it is used | It costs money only when a change needs testing | A change waits about 40 minutes for it, and GitHub needs administrator access to the staging cluster |
| Images by digest, signed, checked at admission | What was tested is exactly what runs | Kyverno is in the path of every pod start |
| Canary on the API with automatic abort | A bad release meets 10% of requests, then stops | Needs traffic to judge; the frontend uses a plain rolling update |
| One NAT per zone in production, one in staging | Losing a zone doesn't cut the others off | Three gateways cost three times as much |
| Prometheus and Loki in the cluster | Portable, no per-metric price | They share the cluster's fate; CloudWatch covers the AWS side |
| Agents may act, inside a fixed menu checked by code | A rollback at 3am doesn't wait for a person | Extra machinery, listed honestly in the gaps |

## When something breaks at 3am

1. Kubernetes and the canary handle the common cases alone: a failing pod is replaced, a bad release never gets past 10%.
2. An alert fires. A bridge in the cluster stores redacted evidence (metrics, logs, events) in a private bucket, and a workflow opens **one** issue per environment.
3. The on-call agent reads the evidence and may do one of three things: roll back, restart, or add pods. Plain code, not the model, validates and commits the choice.
4. If that doesn't help, or it isn't sure, it hands over with what it knows. The person starts from the issue, the [runbook](docs/runbooks/README.md) linked in it, and the Grafana dashboards.

This was exercised with a real fault on staging: see the [incident drill](docs/evidence/incident-drill.md), including what failed on the first attempt.

## Known gaps

The full, deliberately blunt list is in [`docs/known-gaps.md`](docs/known-gaps.md). The ones that matter most:

- **Nobody is paged.** Alerts become GitHub issues.
- **One AWS account and one region**, and staging and production share a DNS zone.
- **Changes are not specified or reviewed before they merge.** Tests and path rules decide; there is no spec-driven process and no reviewing agent.
- **No tracing and no web application firewall.**
- **The Terraform apply role is broad.** Every apply needs a click today. Once safe changes apply themselves, the workflow decides which ones need it, not AWS.
- **Database migrations have no automatic way back**; the agent refuses to roll back across one.

## Repository map

| Path | Contents |
|---|---|
| `*.go`, `articles`, `users`, `common`, `cache` | the API (upstream, plus PostgreSQL, cache, health, metrics) |
| `frontend/` | the Angular frontend |
| `infra/` | Terraform: `bootstrap`, `modules`, `live/<env>/<layer>` |
| `gitops/` | everything ArgoCD installs |
| `.github/` | workflows, their scripts and tests |
| `scripts/ops/` | restore test and helpers |
| `docs/` | decisions, runbooks, evidence, gaps |
| `agents/`, `AGENTS.md` | the rules and the contract the agents worked from |

The application's original README is in [`docs/upstream-readme.md`](docs/upstream-readme.md). License: MIT, as upstream.
