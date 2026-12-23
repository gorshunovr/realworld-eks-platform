# Incident drill: staging, 23 December 2026

A release with a real fault: the new version needs a setting that the deployment doesn't have, so it exits at start. The question was whether the platform protects users, and whether the on-call agent finds the cause and fixes it.

**Result:** users were not affected. The agent fixed it on its second run, after two defects in our own automation were repaired. A third defect, the schedule, was not solved during the drill.

## Timeline (UTC)

| Time | What happened | By |
|---|---|---|
| 05:23 | The faulty change is merged; tests and build pass | person starts it |
| 05:26 | The new image digest is committed for staging | CI |
| 05:28 | The canary's first pod crashes; the old version keeps all traffic | Kubernetes, Argo Rollouts |
| 05:38 | `PodCrashLooping` and `TargetDown` fire; redacted evidence is stored; the rollout is marked degraded | Prometheus, alert bridge |
| 05:41 | **The scheduled check had not started.** It is started by hand and reopens the day's incident issue | person |
| 05:42 | **The agent refuses to act**: it could not find the evidence files. It hands over to the owner | on-call agent |
| 05:49 | The fix for the agent's input is merged | person, coding assistant |
| 06:08 | The owner comments `try again` | person |
| 06:09 | The agent names the cause and chooses a rollback; a script checks and commits it | on-call agent |
| 06:14 | Staging is healthy on the previous version | ArgoCD |
| 06:20 | The fault is reverted on `main` | person, coding assistant |

From the comment to a healthy staging: **under 6 minutes**, about 4 of them waiting for ArgoCD to notice the commit. The site answered with 200 at every check during the drill.

## What the agent said

> The new API pod has been crash-looping since the staging release at about 05:27 UTC because that release requires a public URL setting that is not configured, so a restart or scaling would not help.

That is the fault we planted. First run: 13 turns, 0.11 USD. Second run: 9 turns, 0.35 USD.

## What failed, and what changed

| Defect | Why no test had caught it | Now |
|---|---|---|
| The agent was told to read its evidence, but not the file names, and it cannot list folders | The tests covered the rules around the agent, not a full run | The prompt names every file |
| The incident record could not be stored: the job asked for a role it may not use | Only a run on GitHub shows this | The job gets the bucket name from an earlier job |
| GitHub had never started a scheduled workflow in this repository | Runs by hand and by push worked, so nothing looked broken | A timer inside GitHub stands in, see [known gaps](../known-gaps.md) |

## What it shows

- **The first layer needed no agent.** The canary kept the faulty version away from users.
- **Refusing was the right failure.** Without evidence the agent wrote that a rollback "would be a guess" and stopped.
- **A drill is worth more than unit tests.** Every part had passed its own tests.
