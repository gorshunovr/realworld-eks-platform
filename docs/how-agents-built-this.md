# How agents built this

Most of the code, configuration and documentation here was written by AI agents (Claude Code). A person set the goals, made the decisions listed below, approved each stage and answers for the result.

## Who did what

| Role | Model | Work |
|---|---|---|
| Owner (a person) | | Requirements, decisions, budget, approvals, account access |
| Coordinator | Opus 5.6 | Plan, contract, briefs, review, every AWS and cluster change, merging, some fixes and documents |
| Builders: application, Terraform, GitOps, CI/CD, monitoring, incident agent, operations automation | Sonnet 5.6 | One area each, on a branch of its own |
| Reviewer | Sonnet 5.6 | Compared the work with the contract; could not edit; 7 findings, all fixed |
| Security reviewer | Opus 5.6, once | Looked for ways to misuse the pipeline, permissions and agents; 7 findings, all fixed |

At most three builders worked at once.

## How the work was kept consistent

- **A contract before any code.** [`agents/CONTRACT.md`](../agents/CONTRACT.md) fixes names, ports, secrets, outputs and who owns what. Builders worked in parallel against it without talking to each other.
- **Small briefs.** Each builder started with only its brief and the contract, could edit only its own folders, and reported in at most 20 lines.
- **Tools before models.** Compilers, linters, scanners and tests ran first. A model saw only what failed.
- **Two failed attempts, then stop.** A builder that was stuck reported it instead of trying variations.

## What limited the agents

- Builders had no cloud access. [A hook](../.claude/hooks) blocks AWS, cluster, Terraform apply and push commands for them, and only the coordinator worked with the account, through one scoped role.
- `main` accepts only pull requests with five passing checks. The exception is the deploy key, which commits image digests, the on-call agent's checked actions and requested database operations.
- The owner approved each stage: foundation, staging, production.

## Where it went wrong

Worth knowing before copying this approach:

- **Parts passed their tests and the whole did not work.** Real runs found mismatched webhook certificates, a policy that marked healthy apps as degraded, missing IAM permissions, and an on-call agent that could not find its evidence.
- **The guard hook matches text.** It stopped harmless edits to runbooks that mention cluster commands. That was accepted; the rule is to stop and report, not to work around it.
- **Agents add more than was asked.** The simplest useful correction was to ask what could be removed.

## Agents in operation

Separate from the building, this repository has two agents of its own: an on-call agent that reads logs but writes no code, and a coding agent that writes code but reads no logs. The first has repaired staging twice; the second has had one live run: its change [went to production by itself](evidence/coding-agent.md). Their limits are in the [runbooks](runbooks/README.md) and in [design decision 14](decisions.md#14-an-agent-on-call).
