# Known gaps

What a real production service would need and this exercise leaves out on purpose.

## Operations
- **Nobody is paged.** Alerts become GitHub issues. When the agent hands over it assigns and mentions the owner, and GitHub may email them. There is no on-call schedule, no escalation and no phone call. A real service would send critical alerts to a pager.
- **Nothing reacts for up to 10 minutes.** The path from alert to issue, to the agent and to the closing of an incident depends on a check that runs every 10 minutes. A direct trigger from the cluster would be faster, but the cluster would then hold a GitHub credential; that was decided against.
- **GitHub's own schedules never ran in this repository**, probably because it is a fork. `timer.yml` stands in with an environment wait timer. If one of its runs fails or is cancelled, the chain stops until someone starts it again, and nothing reports that. The weekly API spec check still waits for GitHub's schedule, so for now it is started by hand.
- **Past incidents are stored, not studied.** Records and traces go to the incidents bucket and nothing reads them: nothing searches for patterns, turns repeated incidents into a problem record, or gives earlier fixes to the agent.
- **The corrected teardown script has not run from start to end.** Destroying staging needed two fixes on the way ([evidence](evidence/teardown-staging.md)).
- **Staging takes about 75 minutes to start**, so a small fix needs about three hours to reach production. A job that is killed while it builds or removes staging can leave a Terraform lock that a person must release.
- **The staging role shares the account with production.** Production is denied to it by tag and by name. A production resource with neither would be within its reach; a second account would be the real separation.
- **Incident records live in their environment's bucket.** Destroying staging deletes the staging ones.
- **A rollback does not hold back the next build.** The bad change stays on `main`, so the next push of app code deploys it to staging again, until the coding agent's fix or a person removes it.
- **An attacker keeps one lever.** Causing a real or false alert can make the on-call agent roll back an earlier good release, which starts a coding run on real code, with none of the attacker's text. The run may change code that was fine; CI and staging must catch it.
- **No tracing.** Metrics and logs only.
- **Only image digests and chart versions are staged.** Templates, chart values, policies, the alert bridge and dashboards in `gitops/` are shared: a merge changes staging and prod at once.
- **Staging proves little about some updates.** Automatic updates rest on CI and the staging tests. An update of a GitHub Action or a Terraform provider is not exercised by staging, yet runs in pipelines that hold cloud roles; the 3-day minimum age is the only extra guard. An incident that opens while a promotion's checks run does not stop that merge until the next hourly run.
- **Aborting a canary drops a few requests.** For a moment the load balancer still sends traffic to pods that are gone: 15 of about 4,900 requests in the [drill](evidence/canary-drill.md). Argo Rollouts' ping-pong mode is meant to avoid it.
- **The load test only warns.** Three runs in a row agree within a few percent, but releases with the same code measured 20, 50 and 69 ms at p95, probably because the test machine and its distance to AWS change. Blocking on that would stop good releases, and a real slowdown can hide in it. The canary's limit of 0.5 s catches only large ones. A load generator inside AWS would fix this.
- **A new environment has no public address until its first release.** The site and Grafana share a load balancer, which is created only when the API's services exist.
- **A promoted change is not verified in prod** beyond the canary analysis of the API.

## How changes are developed
The delivery of a change is automated further than its development. Most of the effort went into the first.

- **No specification per change.** The coding agent works from the text of an issue, straight to code. There is no step in which a specification with acceptance criteria is written, agreed and kept, no plan and tasks derived from it, and nothing that traces a requirement to its test. Building the platform did start from a written [contract](../agents/CONTRACT.md), but that covers names and interfaces between the parts, not behaviour. A spec-driven agent lifecycle would add: specification, approval, plan, tests written from the specification, code, review.
- **Nobody reviews a change before it merges.** No person and no reviewing agent reads the code: automated checks and a list of allowed paths decide. During the build one agent reviewed the work against the contract and one reviewed security, once each. A real setup would run separate reviewers on every pull request, for example for correctness, security and infrastructure, and let them block it.
- **There are tests, but no test strategy.** Every pull request that touches the application runs about 90 Go tests, 180 frontend tests and the RealWorld API specification against a real database and cache. Most of these came with the application. What is missing: a coverage threshold (coverage of the Go code is measured but blocks nothing), more than one browser scenario, tests of failure cases such as a lost cache or database, contract tests between frontend and API, and any check that the tests would notice a defect.
- **The coding agent writes its own test and can't run it.** CI runs it for the first time. Nothing proves that the test failed before the change, and the same model that misreads an issue also writes the test for it. If a check fails there is no second attempt.

## Resilience
- **The loss of a node or a zone was not tested.** Production is built for it: three zones, two pods per service, a standby database.
- One region and one AWS account. The organization's policy allows only `us-east-1`.
- A point-in-time restore is manual: a new instance, then point the app at it. The agent restores only from dumps, into the live database, with the API unavailable meanwhile. Alerts may fire during it. A deployment that syncs in the middle of a restore runs `api migrate`, which lets the app write again early.
- The dumps the agent restores from are up to a day old unless someone asked for a backup first.
- AWS Backup is blocked by the organization, so RDS backups, S3 dumps and scheduled disk snapshots replace it. There is no copy in another account.

## Security
- The EKS API endpoint is public but open only to listed addresses. A private endpoint would need a VPN.
- No web application firewall and no DNSSEC.
- Staging and production share one DNS zone, so the DNS controller of one could change records of the other.
- **The apply role is one role.** Automatic and approved applies use the same powerful role, and the approval is enforced by the workflow, not by AWS (`.github/SETUP.md`). Terraform providers and modules run with that role while planning.
- **The list of safe changes is short.** Most real changes still wait for approval. A change is judged by type and a few fields, not by what it does to the running service.

## Application (inherited)
- User names have no unique index in the database.
- Some 422 answers show the text of a database error.
- A negative `limit` in a list request is not capped.
