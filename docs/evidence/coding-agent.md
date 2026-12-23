# From issue to production: 23 December 2026

The first change made by the coding agent and carried to production by the pipeline: [issue #35](https://github.com/gorshunovr/realworld-eks-platform/issues/35), "Cap the limit parameter of the article list and feed".

**Result:** live 1 hour 52 minutes after the label. The label was the only human action on this change.

| Time (UTC) | What happened | By |
|---|---|---|
| 12:11:51 | The label `agent:build` is added | owner |
| 12:13:17 | Pull request #36: the fix in one file, and a new test with 12 cases | coding agent: 13 turns, 28 s, 0.26 USD |
| 12:19:39 | The required checks pass; it merges | pipeline |
| 12:38 | Browser and load test pass on staging | pipeline |
| 13:42:54 | An hour without an incident; the promotion is opened | timer |
| 13:53:11 | Its checks pass; it merges | timer |
| 13:58 | The canary in production gets its first requests | Argo Rollouts |
| 14:03 | Production answers only with the new version; the issue closes itself | pipeline |

## What it showed

- **Nobody read the code before it merged.** Checks and path rules decided, see [known gaps](../known-gaps.md#how-changes-are-developed).
- **The issue went silent after the merge.** The owner could not see where the change was. Issues now report staging, tests and production, and their status follows.
- **Most of the time was waiting:** an hour on purpose, and up to 10 minutes for each step the timer starts.
- **In production only the version was checked,** not the new limit: there are too few articles to see it. The test cases cover it.
