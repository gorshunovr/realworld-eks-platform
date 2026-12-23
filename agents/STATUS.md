# Status

| Stage | State |
|---|---|
| 0. Contract, tools, bootstrap | done, approved by the owner |
| 1. App, Terraform, GitOps, CI/CD | done, approved by the owner |
| 2. Staging | done: automated releases, restore test, incident, canary and admission drills |
| 3. Monitoring, backups, on-call agent | done; the coding agent had its first live run (issue #35): its change merged by itself and passed staging, and is not in production yet |
| 4. Security review | done; all 7 findings fixed |
| 5. Production | live, approved by the owner; checks in `docs/evidence/production.md` |
