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
