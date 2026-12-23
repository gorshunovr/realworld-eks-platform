# Bootstrap

Applied once, by hand, with the account's root user, because nothing else existed. Root isn't used after this. Everything here survives an environment teardown: the state bucket, DNS zone, image repositories and IAM entry points.

| Identity | Who can use it | What it can do |
|---|---|---|
| `rwp-operator` (user) | a person with password and MFA | become `rwp-deployer`, nothing else |
| `rwp-deployer` | the operator, with MFA | build environments |
| `rwp-ci-push` | workflows on `main` | push images |
| `rwp-ci-plan` | pull requests from this repo, `main` | read-only, for Terraform plans |
| `rwp-ci-apply` | jobs in the `infra-*` GitHub environments | build environments |

The deployer can create IAM roles only if they are named `rwp-staging-*` or `rwp-prod-*` and carry the `rwp-boundary` permissions boundary. The boundary stops those roles from changing IAM, reading Terraform state or assuming the roles above, so the deployer can't be used to create an administrator.

GitHub issues this repo's OIDC subject in its immutable form (`repo:owner@id/name@id`), so a deleted and re-registered name can't inherit access. The older `repo:owner/name` form does not match.

**First run on an empty account:** move `backend.tf` aside, run `terraform init` and `apply`, put it back, then run `terraform init -migrate-state`.

## Checkov findings we accept
- `CKV_AWS_1`, `49`, `107` to `111`, `356` on the boundary: a boundary grants nothing. It is a ceiling, so it starts from "everything" and denies.
- `CKV_AWS_273` on the operator: single sign-on belongs to the parent organization, which we don't control. The user has no access key.
- `CKV_AWS_136` on ECR: images are encrypted with the AWS-managed key. A customer key adds cost and nothing this project needs.
