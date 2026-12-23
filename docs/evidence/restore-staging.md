# Restore test: staging

2026-12-23 04:29 UTC, `scripts/ops/restore-test.sh staging`. Result: **PASS**

| Path | Data age when started (RPO) | Time to a usable database (RTO) |
|---|---|---|
| Point-in-time recovery | 3m 52s | 13m 33s (instance available after 12m 12s) |
| Newest S3 dump | 4m 1s | 0m 3s to restore, plus 12m 12s if an instance is needed |

## Rows per table

| Table | Live | Point-in-time copy | Dump copy |
|---|---|---|---|
| article_models | 31 | 31 | 31 |
| article_tags | 30 | 30 | 30 |
| article_user_models | 4 | 4 | 4 |
| comment_models | 369 | 369 | 369 |
| favorite_models | 0 | 0 | 0 |
| follow_models | 0 | 0 | 0 |
| tag_models | 1 | 1 | 1 |
| user_models | 4 | 4 | 4 |

Pass means both copies have every table of the live database and are not empty. Counts differ by what was written after the restore point or the dump.

## Restore into the running environment

2026-12-23 07:51 UTC. The Job that a restore request starts (`gitops/apps/api/templates/operation.yaml`), started by committing its file by hand.

| Step | Result |
|---|---|
| Safety dump of the current state | stored before anything was replaced |
| Writes stopped | 5 seconds (07:51:53 to 07:51:58) |
| Whole Job | about 35 seconds |
| Rows in the articles table | 103 before, 31 after, as in the dump |
| Afterwards | the API accepts a new user |

## Asked for in an issue, then undone

2026-12-23, [#46](https://github.com/gorshunovr/realworld-eks-platform/issues/46) and [#47](https://github.com/gorshunovr/realworld-eks-platform/issues/47). The owner opened and labelled both issues; nobody did anything else.

| | #46: latest backup | #47: undo it |
|---|---|---|
| Source | daily dump of 12:19 UTC | safety dump made by #46 |
| From the label to the closed issue | about 5 minutes | about 5 minutes |
| From stopped writes to the committed restore | 6 seconds | 6 seconds |
| Rows in the articles table | 31 before, 0 after | 0 before, 31 after |
| Rows in the comments table | 389 before, 0 after | 0 before, 389 after |

The daily dump was empty: it was taken after staging was built and before the tests wrote anything. Counting the rows inside both dumps confirmed that each restore matches its source.

The tests delete what they create, and the application only marks rows as deleted. All 31 articles are such rows, so the API lists none of them, before or after. The restored tag is visible in the API.

Not tested: a restore asked for in an issue in production, where it is switched off, and point-in-time recovery asked for in an issue.
