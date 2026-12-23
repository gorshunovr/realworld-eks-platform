# How to work with this repository

For the owner and for anyone who takes it over. You work with **issues, labels and the Actions tab**. Agents and workflows do the rest.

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

Nothing skips staging. Staging stops by itself when nothing needs it.

## What do you want to do?

| I want to | Do this | What happens |
|---|---|---|
| **Fix a bug or add something small** | Open an issue, describe the result you expect, add the label `env:prod`, then `agent:build` | The coding agent opens a pull request. It merges by itself if the checks pass and it only touches application code, new tests or docs; otherwise it waits for you |
| **Get a plan first** | The same, with `agent:plan` | A comment with the plan. Add `agent:build` when you agree |
| **Answer an agent** | Comment on its issue | It continues. No label is needed |
| **Change something yourself** | Open a pull request and merge it | The same path as above |
| **Update dependencies** | Nothing. To start one now, tick its box in the *Dependency Dashboard* issue | Renovate opens pull requests every Monday and merges those that pass |
| **Use staging yourself** | **Actions → Staging → Run workflow → up** | About 75 minutes later it is up, and it stays until you choose **down** (about 30 minutes) |
| **Back up or restore a database** | Issue with the environment's label: "Restore staging from the latest backup", then `agent:build` | See [the backup runbook](runbooks/backup.md). That environment must be up, and `RESTORE_ENVS` must name it |
| **Promote now, without the hour** | **Actions → Promote to prod → Run workflow**, then merge its pull request | The staging tests must still have passed |
| **Change AWS resources** | Pull request in `infra/`, then approve the run in **Actions → Infra** | Staging gets the change when it is next built |

Only the owner's labels and comments start an agent. Anyone else's are ignored, and an agent label set by someone else is removed.

## Where to look

| Question | Place |
|---|---|
| Is staging up, and why? | The open issue *Staging session*. No open one: staging is down |
| What broke? | Issues with the label `incident`, at most one per environment |
| What waits for me? | Issues with `needs-human`; open pull requests; **Actions** runs that wait for approval |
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
| `TIMER` | `false` | No automatic check at all: no incidents, promotion, or starting and stopping of staging. To resume, set `true` and run **Actions → Timer** once |

## Costs

Production costs about $13 a day. Staging costs about $8.50 for a full day, and one test cycle is roughly three to four hours. An agent run may use at most $3 of the API key.

## Taking it over

1. Fork or copy the repository, then follow [`infra/bootstrap`](../infra/bootstrap/README.md) and [`.github/SETUP.md`](../.github/SETUP.md) for your account, domain and repository.
2. The owner is the account that owns the repository; agents obey only that account. In an organization the owner is not a person, so change `repository_owner_id` in the workflows to the id of a person first.
3. Read [known gaps](known-gaps.md) before using this for something real.
