# Pipeline setup

| Workflow | When | What |
|---|---|---|
| `ci.yml` | pull requests, `main` | required checks `app`, `frontend`, `terraform`, `gitops`, `security` |
| `build.yml` | app changes on `main` | build, scan, push, sign, write the digests to staging |
| `staging-verify.yml` | digest or staging chart version commit, and after staging is built | waits for ArgoCD, then Playwright and k6 against staging, status `staging-verified` |
| `promote.yml` | from `timer.yml` when something waits, manual | pull request copying verified digests and chart versions to prod; tells issues where their change is |
| `incidents.yml` | every 10 minutes from `timer.yml` | alerts to issues; starts the on-call agent; issue while prod is down; weekly cost reminder |
| `agent.yml` | from `incidents.yml`; your agent label or comment | the on-call and coding agents |
| `staging.yml` | by hand, and from `timer.yml` when something waits | builds staging when a new version waits for its tests, removes it when nothing needs it |
| `infra.yml` | `infra/` pull requests, merges, manual | plan; apply `network`, `cluster`, `data`: safe plans alone, others after approval |
| `timer.yml` | started once by hand, then every 10 minutes | starts `incidents.yml` every time, and the automatic `promote.yml` and `staging.yml` only when `timer.py` finds something for them to do. When only a person or a new version can change the state, `waiting.py` opens the issue *Production waits for you* and no run starts for it any more. It replaces GitHub's own schedules, which rarely run in this fork |
| `spec.yml` | weekly | API spec against upstream HEAD |

`build.yml` must keep its name and path: they are the signing identity Kyverno checks.

## Repository settings

**Variables:** `AWS_REGION`, `ECR_REGISTRY`, `ROLE_PUSH`, `ROLE_PLAN`, `ROLE_APPLY`, `ROLE_STAGING` (empty = `staging.yml` does nothing), `DOMAIN` (prod host; staging is `staging.` in front), `STAGING_UP` (`true` only if you built staging from a laptop; `staging.yml` then leaves it alone), `PROD_UP`, `AUTO_PROMOTE` (`true` promotes every verified change, not only Renovate's), `PROMOTE_SOAK_MINUTES` (default 60), `AGENT_ENABLED` (`true` lets the agent run), `AGENT_ACT_ENVS` (where it may act alone, for example `staging prod`; elsewhere it only comments a plan), `TIMER` (`true` keeps `timer.yml` going), `RESTORE_ENVS` (where a restore you ask for may run, for example `staging`; empty = nowhere, `docs/runbooks/backup.md`).

**Repository secret:** `AWS_ACCOUNT_ID`, only so that GitHub hides it in logs.

**Environments**, all limited to the `main` branch:

| Environment | Secrets | Reviewers |
|---|---|---|
| `release` | `DEPLOY_KEY`: private half of a deploy key with write access | none |
| `infra-staging`, `infra-prod` | `OPERATOR_CIDRS`, a JSON list of CIDRs | yourself, so every apply needs your click (see below) |
| `infra-approval` | none | yourself |
| `staging-lifecycle` | `OPERATOR_CIDRS` | none |
| `agent` | `ANTHROPIC_API_KEY` (on-call agent and plans) | none |
| `coder` | `ANTHROPIC_API_KEY` (every run that can write code) | none |
| `timer` | none; a wait timer of 10 minutes | none |

## Two agents

The **on-call agent** reads logs and evidence and may only pick from the fixed menu; it writes no code. The **coding agent** (label `agent:build` on your own issue, or a task after a rollback) writes code and reads no logs, bundles or on-call text: its job runs in `coder`, whose only AWS role (`rwp-<env>-trace-writer`) can store a trace and read nothing. After a rollback, `incidents.yml` opens a `code-task` issue made only of checked values (`handoff.py`) and starts one run.

Its pull request merges by itself when `merge_gate.py` allows every path (application code without schema files, `frontend/src`, new test files, docs without runbooks) and the five checks pass; anything else waits for you. To promote such a fix to prod without a click, set `AUTO_PROMOTE`. A rollback stops holding automatic promotion once its incident is closed and the merged fix of its task is in what staging runs.

### Terraform that applies itself

`infra.yml` applies a plan alone only if `.github/scripts/infra_classify.py` calls it SAFE: nothing but create or in-place update of the few resource types in its `ALLOWED` list, no unknown values where they matter, no drift reverted. Everything else waits for your click on `infra-approval`. A first build of an environment is never SAFE.

This is built but not switched on: `infra-staging` and `infra-prod` still have a reviewer. To switch over, in this order: create `infra-approval` with yourself as reviewer (the workflow refuses to run without it), merge, then remove the reviewer from `infra-staging` and `infra-prod`.

**The trade-off, plainly.** With the reviewers, AWS itself requires your click: the apply role trusts only `infra-staging` and `infra-prod`. After the switch, the click is enforced by the workflow file, not by AWS. Any job on `main` that names `infra-staging` or `infra-prod` gets PowerUser and environment IAM without asking. So whoever can put a workflow on `main` can change production: you, a merged pull request (also a dependency update of an action, if Renovate merges it by itself), and anything holding the deploy key, which bypasses the ruleset. Today's guards are that the agent refuses changes under `.github/` and that the deploy key is only in `release`. Keeping the reviewers instead means every apply needs a click again. A real service would give automatic applies their own role with only the permissions of the safe types; that is a change in `infra/bootstrap`.

**Ruleset for `main`:** require a pull request and the five checks; block force pushes; bypass list: **Deploy keys** (for the digest commit).

**Actions:** allow GitHub Actions to create pull requests (for `promote.yml`); require approval for workflows from outside collaborators.

**Renovate:** the tool versions and hashes in `.github/scripts/install-tools.sh` are raised by hand; the rest is below.

## Releases without a person

Renovate pull request (all update types, majors one each, at least 3 days after the release) → required checks → merge → staging → `staging-verify.yml` → a soak of `PROMOTE_SOAK_MINUTES` (default 60) with no incident → `promote.yml` opens the promotion, which merges when its checks pass. Staging starts and stops for this by itself (`staging.yml`).

Set up once:
1. Install the [Renovate app](https://github.com/apps/renovate) for this repository only.
2. Settings → General → Pull Requests: **Allow squash merging**.
3. Keep the ruleset as it is, with **no required approvals** (else nothing merges by itself). Do not add Renovate to the bypass list.
4. Set the variable `ROLE_STAGING`: without staging nothing is verified, so nothing reaches prod.
5. Set the variable `TIMER` to `true` and run **Actions → Timer** once.

**Who merges** (`.github/renovate.json`): Renovate itself, once every check is green, for minor, patch and image digest updates of the application, and minor and patch updates of the Helm charts. You merge the rest: major versions, Terraform, GitHub Actions, local development images and the agent's Claude Code version. To pause it, set both `"automerge": true` to `false`.

**Security fixes** don't wait for Monday or the 3 days: Renovate compares direct dependencies with osv.dev at each of its runs and opens one pull request per fix. The same rules decide who merges it. Indirect dependencies are covered by the scans in CI and in the build, not by this.

Renovate merges only its own pull requests; `promote.yml` merges only the pull request it opened itself.

**What goes to prod alone:** changes whose every commit is a merged pull request of the Renovate app (numeric id in `promote_gate.py`). Anything else waits for **Run workflow** on `promote.yml`, unless the repository variable `AUTO_PROMOTE` is `true`.

**What stops it:** an open incident, a staging incident since the verification, or a rollback by the agent. After a rollback, run `promote.yml` by hand once (merge its pull request), or see "Two agents" below; automatic promotion then resumes.

## k6 baseline

`tests/perf/baseline.json` holds the values of a good staging run; each run prints new ones. With `mode` `warn` a regression is reported but blocks nothing. Results from GitHub's machines vary too much for `block` (`docs/known-gaps.md`).
