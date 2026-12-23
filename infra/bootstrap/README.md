# Bootstrap

Applied once, by hand, with the account's root user, because nothing else existed. Root is needed again only to change this folder. Everything here survives an environment teardown: the state bucket, DNS zone, image repositories and IAM entry points.

| Identity | Who can use it | What it can do |
|---|---|---|
| `rwp-operator` (user) | a person with password and MFA | become `rwp-deployer`, nothing else |
| `rwp-deployer` | the operator, with MFA | build environments |
| `rwp-ci-push` | workflows on `main` | push images |
| `rwp-ci-plan` | pull requests from this repo, `main` | read-only, for Terraform plans; can't read log contents |
| `rwp-ci-apply` | jobs in the GitHub environments `infra-staging` and `infra-prod` | build environments |
| `rwp-ci-staging` | jobs in the GitHub environment `staging-lifecycle` | build and remove staging without a click; prod, its state, its DNS names and the image repositories are denied |

The deployer can create IAM roles only if they are named `rwp-staging-*` or `rwp-prod-*` and carry the `rwp-boundary` permissions boundary. The boundary stops those roles from changing IAM, reading Terraform state or assuming the roles above, so the deployer can't be used to create an administrator.

GitHub issues this repo's OIDC subject in its immutable form (`repo:owner@id/name@id`), so a deleted and re-registered name can't inherit access. The older `repo:owner/name` form does not match.

**First run on an empty account:** move `backend.tf` aside, run `terraform init` and `apply`, put it back, then run `terraform init -migrate-state`.

## Signing in
`aws login --profile rwp-operator` with MFA, then use the `rwp-tf` profile for Terraform. It runs `aws configure export-credentials --profile rwp`, because the Terraform provider can't chain from an `aws login` session by itself.

Accepted Checkov findings are skipped inline, each with its reason.
