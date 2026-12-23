# Pipeline setup

| Workflow | When | What |
|---|---|---|
| `ci.yml` | pull requests, `main` | required checks `app`, `frontend`, `terraform`, `gitops`, `security` |
| `build.yml` | app changes on `main` | build, scan, push, sign, write the digests to staging |
| `staging-verify.yml` | digest commit | Playwright and k6 against staging, status `staging-verified` |
| `promote.yml` | manual | pull request copying the verified digests to prod |
| `infra.yml` | `infra/` pull requests, manual | plan; apply `network`, `cluster`, `data` |
| `uptime.yml` | every 15 minutes, weekly | issue while prod is down; cost reminder |
| `spec.yml` | weekly | API spec against upstream HEAD |

`build.yml` must keep its name and path: they are the signing identity Kyverno checks.

## Repository settings

**Variables:** `AWS_REGION`, `ECR_REGISTRY`, `ROLE_PUSH`, `ROLE_PLAN`, `ROLE_APPLY`, `DOMAIN` (prod host; staging is `staging.` in front), `STAGING_UP`, `PROD_UP`, `AGENT_ENABLED` (`true` lets the agent run), `AGENT_ACT_ENVS` (where it may act alone, for example `staging prod`; elsewhere it only comments a plan).

**Repository secret:** `AWS_ACCOUNT_ID`, only so that GitHub hides it in logs.

**Environments**, all limited to the `main` branch:

| Environment | Secrets | Reviewers |
|---|---|---|
| `release` | `DEPLOY_KEY`: private half of a deploy key with write access | none |
| `infra-staging`, `infra-prod` | `OPERATOR_CIDRS`, a JSON list of CIDRs | yourself |

**Ruleset for `main`:** require a pull request and the five checks; block force pushes; bypass list: **Deploy keys** (for the digest commit).

**Actions:** allow GitHub Actions to create pull requests (for `promote.yml`); require approval for workflows from outside collaborators.

**Renovate:** install the Renovate app on the repository; it reads `.github/renovate.json`. The tool versions and hashes in `.github/scripts/install-tools.sh` are raised by hand.

## k6 baseline

`tests/perf/baseline.json` starts without numbers, so nothing is compared. Copy the values printed by the first good staging run into `baseline`, and change `mode` to `block` once the numbers are stable.
