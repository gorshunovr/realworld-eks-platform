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

## Asking the agent for a backup or a restore
Open an issue yourself that names the environment, then add the label `agent:build`:

- "Take an extra backup of staging."
- "Restore staging from the latest backup."
- "Undo the restore of staging." (restores the safety dump of the last restore)

Only issues opened by the owner count, never incidents. Restores work only where the repository variable `RESTORE_ENVS` says (for example `staging`). One operation per issue.

What a restore does, in an in-cluster Job (`gitops/apps/api/templates/operation.yaml`) that the workflow commits and removes again: fetch the newest dump, stop the app's writes (its database role may not log in), dump the current data to `pre-restore/` and check it is there, restore in one transaction that commits only if the row counts match the dump, let the app log in again. The API is unavailable meanwhile. The issue gets the data age, the times, the row counts and how to undo, and is closed if all went well. **Take a backup before a load test**: else the latest dump is last night's.

If it stops half-way, the data is the old one (one transaction), and the sync that removes the Job runs `api migrate`, which gives the app its login back. If `gitops/apps/api/operations/<env>.yaml` still holds an operation after the run ended, empty it (keep the comment line).

## Restoring by hand, and point-in-time
The agent does not do point-in-time restores. `scripts/ops/restore-test.sh <env>` proves both ways back without touching the live database, and its commands are the ones to use for real. A point-in-time restore creates a **new** instance; the app must then be pointed at it.

**Escalate** when neither way works. Do not deploy migrations until one does.
