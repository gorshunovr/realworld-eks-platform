# Production: first build and checks, 23 December 2026

## Build

| Time (UTC) | Step |
|---|---|
| 06:17 to 06:20 | `network`: 46 resources |
| 06:20 to 06:32 | `cluster`: 132 resources |
| 06:32 to 06:49 | `data`: 22 resources, most of the time for the Multi-AZ database |
| 06:49 to 06:55 | `argocd`: 3 resources |
| 06:55 to 07:03 | ArgoCD installs the platform from Git, without a manual step |
| 07:46 | The first release is promoted: the two image digests staging had verified |
| 07:52 | The API and frontend are healthy |

From nothing to a complete platform: **46 minutes**. The release then waited for staging, which was busy with the [canary drill](canary-drill.md).

## Checks

| Check | Result |
|---|---|
| HTTPS, redirect from HTTP, security headers | 200, 301, present |
| Browser test: register, log in, publish, comment, log out | passed |
| 10 virtual users for 45 s | 1,300 requests, no errors, p95 182 ms from a laptop in Europe |
| One API pod deleted during the same load | 1,305 requests, no errors; two pods ready again after 8 s |
| API pods, and frontend pods | each pair on two different nodes |
| Frontend pod to the database address | blocked |
| Internet to the database address | blocked |
| Grafana without a login: API, metrics page | 401, redirect to the login |
| Database backup job | completed, dump in S3 |
| RDS point-in-time recovery, daily volume snapshots | active |
| Prometheus targets | 47 of 47 up, no alert firing |
| Logs in Loki | from all 10 namespaces that run pods |

## Not checked in production

The restore, the incident drill and the canary abort were tested on staging only. The loss of a node or a zone was not tested anywhere.
