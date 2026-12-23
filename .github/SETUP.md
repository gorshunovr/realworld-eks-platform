# Pipeline setup

| Workflow | When | What |
|---|---|---|
| `ci.yml` | pull requests, `main` | required checks `app`, `frontend`, `terraform`, `gitops`, `security` |
| `build.yml` | app changes on `main` | build, scan, push, sign, write the digests to staging |
| `staging-verify.yml` | digest commit | Playwright and k6 against staging, status `staging-verified` |
| `promote.yml` | manual | pull request copying the verified digests to prod |
| `infra.yml` | `infra/` pull requests, merges, manual | plan; apply `network`, `cluster`, `data`: safe plans alone, others after approval |
| `uptime.yml` | every 15 minutes, weekly | issue while prod is down; cost reminder |
| `spec.yml` | weekly | API spec against upstream HEAD |

`build.yml` must keep its name and path: they are the signing identity Kyverno checks.

## Repository settings

**Variables:** `AWS_REGION`, `ECR_REGISTRY`, `ROLE_PUSH`, `ROLE_PLAN`, `ROLE_APPLY`, `DOMAIN` (prod host; staging is `staging.` in front), `STAGING_UP`, `PROD_UP`, `AGENT_ENABLED` (`true` lets the agent run), `AGENT_ACT_ENVS` (where it may act alone, for example `staging prod`; elsewhere it only comments a plan), `RESTORE_ENVS` (where a restore you ask for may run, for example `staging`; empty = nowhere, `docs/runbooks/backup.md`).

**Repository secret:** `AWS_ACCOUNT_ID`, only so that GitHub hides it in logs.

**Environments**, all limited to the `main` branch:

| Environment | Secrets | Reviewers |
|---|---|---|
| `release` | `DEPLOY_KEY`: private half of a deploy key with write access | none |
| `infra-staging`, `infra-prod` | `OPERATOR_CIDRS`, a JSON list of CIDRs | **none** (see below) |
| `infra-approval` | none | yourself |

### Terraform that applies itself

`infra.yml` applies a plan alone only if `.github/scripts/infra_classify.py` calls it SAFE: nothing but create or in-place update of the few resource types in its `ALLOWED` list, no unknown values where they matter, no drift reverted. Everything else waits for your click on `infra-approval`. A first build of an environment is never SAFE.

To switch over, in this order: create `infra-approval` with yourself as reviewer (the workflow refuses to run without it), merge, then remove the reviewer from `infra-staging` and `infra-prod`.

**The trade-off, plainly.** Before, AWS itself required your click: the apply role trusts only `infra-staging` and `infra-prod`, and both had a reviewer. After the switch, the click is enforced by the workflow file, not by AWS. Any job on `main` that names `infra-staging` or `infra-prod` gets PowerUser and environment IAM without asking. So whoever can put a workflow on `main` can change production: you, a merged pull request (also an automatically merged dependency update of an action), and anything holding the deploy key, which bypasses the ruleset. Today's guards are that the agent refuses changes under `.github/` and that the deploy key is only in `release`. Keeping the reviewers instead means every apply needs a click again. A real service would give automatic applies their own role with only the permissions of the safe types; that is a change in `infra/bootstrap`.

**Ruleset for `main`:** require a pull request and the five checks; block force pushes; bypass list: **Deploy keys** (for the digest commit).

**Actions:** allow GitHub Actions to create pull requests (for `promote.yml`); require approval for workflows from outside collaborators.

**Renovate:** install the Renovate app on the repository; it reads `.github/renovate.json`. The tool versions and hashes in `.github/scripts/install-tools.sh` are raised by hand.

## k6 baseline

`tests/perf/baseline.json` starts without numbers, so nothing is compared. Copy the values printed by the first good staging run into `baseline`, and change `mode` to `block` once the numbers are stable.
