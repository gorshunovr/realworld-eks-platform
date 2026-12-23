# Known gaps

What a real production service would need and this exercise leaves out on purpose.

## Operations
- **Nobody is paged.** Critical alerts become GitHub issues, and GitHub may email the owner about them. There is no on-call schedule, no escalation and no phone call. A real service would send critical alerts to a pager.
- **GitHub starts scheduled jobs late at busy times.** The path from alert to issue depends on one. A direct, authenticated trigger from the cluster would be faster, but the cluster would then hold a GitHub credential.
- **Past incidents are stored, not studied.** Nothing searches them for patterns, turns repeated incidents into a problem record, or gives earlier fixes to the agent.
- **No tracing.** Metrics and logs only.

## Resilience
- One region and one AWS account. The organization's policy allows only `us-east-1`.
- A restore is tested up to a working copy of the data. Pointing the app at the copy is a manual step.
- AWS Backup is blocked by the organization, so RDS backups, S3 dumps and scheduled disk snapshots replace it. There is no copy in another account.

## Security
- The EKS API endpoint is public but open only to listed addresses. A private endpoint would need a VPN.
- No web application firewall and no DNSSEC.
- Staging and production share one DNS zone, so the DNS controller of one could change records of the other.

## Application (inherited)
- User names have no unique index in the database.
- Some 422 answers show the text of a database error.
- A negative `limit` in a list request is not capped.
