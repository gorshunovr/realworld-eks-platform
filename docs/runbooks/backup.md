# Database backup

**Alerts:** `BackupMissing` (critical, no success for 26 hours), `BackupJobFailed` (warning)

**Meaning:** the daily dump to S3 is not working. RDS point-in-time recovery is separate and probably still fine: check it first.

## First checks
1. `aws rds describe-db-instances --db-instance-identifier rwp-<env>-db --query 'DBInstances[0].LatestRestorableTime'`: a few minutes old?
2. `kubectl -n app get cronjob,jobs`
3. `kubectl -n app logs job/<newest db-backup job> --all-containers`

## Likely causes and fixes
| Sign | Do |
|---|---|
| Container `dump` failed | Database credentials or version. `pg_dump` must not be older than the server. |
| The upload failed | S3 permission: is the `db-backup` Pod Identity association there? |
| `DeadlineExceeded` | The dump takes over an hour. Raise `activeDeadlineSeconds`. |
| No job at all | Is the CronJob suspended or missing? |

Run it now: `kubectl -n app create job db-backup-manual-$(date +%s) --from=cronjob/db-backup`

## Restoring
`scripts/ops/restore-test.sh <env>` proves both ways back without touching the live database, and its commands are the ones to use for real. A real restore creates a **new** instance; the app must then be pointed at it.

**Escalate** when neither way works. Do not deploy migrations until one does.
