# How to work with this repository

For the owner and for anyone who takes it over. You work with **issues, labels and the Actions tab**. Agents and workflows do the rest.

**Contents:** [the path of every change](#the-path-of-every-change) · [what do you want to do?](#what-do-you-want-to-do) · [labels](#labels) · [addresses](#addresses) · [logins and passwords](#logins-and-passwords) · [where to look](#where-to-look) · [when something breaks](#when-something-breaks) · [how to stop it](#how-to-stop-it) · [costs](#costs) · [taking it over](#taking-it-over) · [every process in detail](#every-process-in-detail)

## The path of every change

```mermaid
flowchart LR
  R[Renovate] --> PR[Pull request]
  A[Coding agent] --> PR
  P[Person] --> PR
  PR -->|five checks pass| M[main]
  M -->|build, scan, sign| S[Staging: starts by itself if it is down]
  S -->|browser and load test| W[One hour without an incident]
  W --> C[Production: 10%, 50%, 100%]
```

Application images and chart versions never skip staging. Other changes in `gitops/` reach both environments at the merge. Staging stops by itself when nothing needs it, unless you started it by hand.

## What do you want to do?

| I want to | Do this | What happens |
|---|---|---|
| **Fix a bug or add something small** | Open an issue, describe the result you expect, add the label `env:prod`, then `agent:build` | The coding agent opens a pull request. It merges by itself if the checks pass and it only touches application code, new tests or docs; otherwise it waits for you. The issue then says when the change is on staging, when it passed its tests and when it is live, and closes itself. If tests fail, or it isn't live 5 hours after the merge, it gets `needs-human` and is assigned to you |
| **Get a plan first** | The same, with `agent:plan` | A comment with the plan. Add `agent:build` when you agree |
| **Answer an agent** | Comment on its issue | It continues. No label is needed |
| **Change something yourself** | Open a pull request and merge it | The same path as above |
| **Update dependencies** | Nothing. To start one now, tick its box in the *Dependency Dashboard* issue | Renovate opens pull requests every Monday, and for a known vulnerability at once. Minor updates of the application and the Helm charts merge by themselves. You merge major versions, Terraform and tooling |
| **Use staging yourself** | **Actions → Staging → Run workflow → up** | About 40 minutes later it is up, and it stays until you choose **down** (about 30 minutes). **down** is refused while an agent, a build or a test runs |
| **Back up or restore a database** | Issue with the environment's label: "Restore staging from the latest backup", then `agent:build` | See [the backup runbook](runbooks/backup.md). That environment must be up. For a restore, `RESTORE_ENVS` must also name it |
| **Promote now, without the hour** | Add `promote:now` to the issue of the change, or to the incident it fixes. At any time: also before the change is on staging | As soon as the staging tests have passed, the promotion merges after its own checks (about 5 minutes), also while production has an incident. The canary still applies. An incident on staging still stops it. Everything else staging has verified goes along |
| **The same without an issue** | **Actions → Promote to prod → Run workflow**, then merge its pull request | The staging tests must still have passed |
| **Change AWS resources** | Pull request in `infra/`, then approve the run in **Actions → Infra** | Applied to the environments that are up; staging that is down gets it when it is next built. The `argocd` layer is applied from a laptop |

## Labels

A label is an order only when **the owner** adds it, on an issue **the owner** opened. Text by anyone else never reaches a model, and an agent label or `promote:now` added by someone else is removed.

| Label | Who sets it | Meaning |
|---|---|---|
| `env:prod`, `env:staging` | you, before the agent label | The environment the issue is about. The agent's log is stored there, so it must be up. With staging down, use `env:prod` |
| `agent:plan` | you | Read the issue and write a plan as a comment; change nothing |
| `agent:build` | you, **last** | Write the change and open a pull request, or run the backup or restore you asked for |
| `promote:now` | you | Don't wait the hour before production. Counts for one promotion, then it is removed |
| `incident` | the workflow | Opened from an alert, closed when the alerts stop. A comment from you is enough to steer the on-call agent; `agent:build` is refused here |
| `needs-human` | an agent or workflow | It stopped and waits for you. Your next comment on an incident removes it and starts the agent again |
| `code-task` | the workflow | After a rollback: the task for the coding agent. Leave it alone |
| `staging` | the workflow | The issue that shows the state of staging. Leave it alone |

**The status of an issue** says who has it now, for every issue the workflows open or work on. Workflow code sets it at fixed steps; a model neither chooses it nor could change it:

| Status | Meaning |
|---|---|
| *Todo* | It waits for you, or for the agent to start |
| *In progress* | An agent or workflow is on it. For the staging issue and the reminder about production: that environment is running |
| *In review* | The change is on staging, or a plan is ready to read |
| *Done* | Live, restored, resolved or stopped; the issue is closed |

Adding `agent:build` starts one run. To start another, comment on the issue.

## Addresses

`<host>` is written down in the [runbooks](runbooks/README.md#at-3am); staging has its own.

| What | Address |
|---|---|
| Site | `https://<host>/` |
| API | `https://<host>/api/tags`; running version: `https://<host>/api/version` |
| Grafana | `https://grafana.<host>/` |
| ArgoCD | not public: see below, then `https://localhost:8443` |
| Prometheus, Alertmanager | not public; use Grafana, or `kubectl -n monitoring port-forward svc/prometheus-operated 9090` (Alertmanager: `svc/alertmanager-operated 9093`) |
| Workflows, start and approve | [Actions](https://github.com/gorshunovr/realworld-eks-platform/actions) |
| Incidents | [open incidents](https://github.com/gorshunovr/realworld-eks-platform/issues?q=is%3Aopen+label%3Aincident), [waiting for you](https://github.com/gorshunovr/realworld-eks-platform/issues?q=is%3Aopen+label%3Aneeds-human) |
| State of staging | [staging sessions](https://github.com/gorshunovr/realworld-eks-platform/issues?q=label%3Astaging) |
| Variables, secrets, environments | Repository **Settings**, for administrators |

## Logins and passwords

No password is in this repository. Terraform creates them, AWS Secrets Manager keeps them, and you need the AWS role `rwp-deployer` ([signing in](../infra/bootstrap/README.md#signing-in)). `<env>` is `prod` or `staging`. Run these in your own terminal, not in a chat or a workflow:

```sh
export AWS_PROFILE=rwp-tf AWS_REGION=us-east-1

# Grafana: user name and password
aws secretsmanager get-secret-value --secret-id rwp/<env>/grafana --query SecretString --output text

# The cluster. Only from an address in operator_cidrs
aws eks update-kubeconfig --name rwp-<env>

# ArgoCD: user "admin" and this password, at https://localhost:8443 while the second command runs
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
kubectl -n argocd port-forward svc/argocd-server 8443:443
```

| Secret | Holds |
|---|---|
| `rwp/<env>/grafana` | Grafana login of the administrator. Never share it |
| `rwp/<env>/grafana-viewer` | Read-only Grafana login, for other people. Holders can also read all pod logs |
| `rwp/<env>/db-app`, `rwp/<env>/db-master` | the application's database login; where the administrator's is. The database accepts connections only from the cluster |
| `rwp/<env>/valkey`, `rwp/<env>/jwt` | cache password, key that signs user sessions |
| GitHub: `ANTHROPIC_API_KEY` in `agent` and `coder` | the agents' keys. GitHub never shows them again; replace them under Settings → Environments |

The site has no default user: register one on its *Sign up* page.

## Where to look

| Question | Place |
|---|---|
| Is staging starting, up or stopping, and why can't it stop now? | The open issue *Staging session*. No open one: staging is down |
| What broke? | Issues with the label `incident`, at most one per environment |
| What waits for me? | Issues with `needs-human`; open pull requests; **Actions** runs that wait for approval. Within about 10 minutes, a comment that mentions you appears in the pull request of such a run |
| What runs in production? | `gitops/apps/*/envs/prod.yaml`, or `/api/version` on the site |
| How is it doing? | Grafana |

## When something breaks

Do nothing at first. Within 10 minutes an issue opens and the on-call agent may roll back, restart or add pods. If it can't help, it adds `needs-human` and assigns you. Then comment on the issue with what it should try, or follow the [runbook](runbooks/README.md) it links.

## How to stop it

Settings → Secrets and variables → Actions → Variables:

| Variable | Set to | Effect |
|---|---|---|
| `AGENT_ENABLED` | `false` | No agent runs |
| `AGENT_ACT_ENVS` | `staging` | The on-call agent only advises in production |
| `AUTO_PROMOTE` | `false` | Only dependency updates reach production by themselves |
| `TIMER` | `false` | No automatic check at all: no incidents, uptime check, promotion, issue progress, or starting and stopping of staging. To resume, set `true` and run **Actions → Timer** once |

## Costs

Production costs about $13 a day. Staging costs about $8.50 for a full day, and one test cycle is roughly three to four hours. An agent run may use at most $3 of the API key.

## Taking it over

1. Fork or copy the repository. Replace the repository address in `gitops/` (ArgoCD sources, the signing identity Kyverno checks, runbook links), and the state bucket, domain and repository identity in `infra/`. Then follow [`infra/bootstrap`](../infra/bootstrap/README.md) and [`.github/SETUP.md`](../.github/SETUP.md).
2. The owner is the account that owns the repository; agents obey only that account. In an organization the owner is not a person, so change `repository_owner_id` in the workflows to the id of a person first.
3. Read [known gaps](known-gaps.md) before using this for something real.

## Every process in detail

| Process | Described in |
|---|---|
| Set up GitHub: variables, secrets, environments, branch rules | [`.github/SETUP.md`](../.github/SETUP.md) |
| The two agents, and what the coding agent may merge | [SETUP: two agents](../.github/SETUP.md#two-agents) |
| Releases and promotion without a person, and what stops them | [SETUP: releases](../.github/SETUP.md#releases-without-a-person) |
| Which Terraform changes wait for approval | [SETUP: Terraform](../.github/SETUP.md#terraform-that-applies-itself) |
| Incidents, what the on-call agent may do, stopping it | [runbooks](runbooks/README.md) |
| Backup and restore | [backup runbook](runbooks/backup.md) |
| Building or removing an environment from a laptop | [README: setup](../README.md) |
| AWS identities and signing in | [`infra/bootstrap`](../infra/bootstrap/README.md) |
| Why it is built this way | [design decisions](decisions.md) |
| Names and interfaces between the parts | [contract](../agents/CONTRACT.md) |
| How agents built it | [how agents built this](how-agents-built-this.md) |
| What was tested, with results | [evidence](evidence) |
