#!/usr/bin/env python3
"""Tells the owner, in the pull request, that a run of its commit waits for their approval.

    approvals.py     used by promote.yml, which timer.py starts while such a run waits

GitHub shows a waiting run only under Actions. One comment per run and job, so a run with
three approvals gets three comments, each when it is due. Runs that wait for a timer and not
for a person are left out. No model is involved.
"""
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gate_filter import BOT_ID  # noqa: E402

HINTS = {  # by environment
    "infra-approval": "Read the list of changes in the run's summary first. Approving applies exactly that list.",
    "infra-prod": "The first time, this lets Terraform make the list of changes, and applies only those that the "
                  "rules call safe. The same list is already in the summary of the pull request's own Infra run "
                  "(*Checks > Infra > Summary*). After `infra-approval`, this applies the list you approved.",
}
HINTS["infra-staging"] = HINTS["infra-prod"]


def marker(run, job):
    return f"<!-- rwp-approval:{run} {job} -->"


def due(run, jobs, pending, bodies):
    """[(marker, text)] to post. pending: the environments the run waits for; bodies: our
    own comments so far."""
    people = [p["environment"]["name"] for p in pending if p["reviewers"]]
    out = []
    for name in (j["name"] for j in jobs if j["status"] == "waiting") if people else ():
        mark = marker(run["id"], name)
        if any(body.startswith(mark) for body in bodies):
            continue
        hints = "".join(f"\n- `{env}`: {HINTS.get(env, 'needs your approval.')}" for env in people)
        out.append((mark, f"**Waiting for your approval:** {run['name']}, job `{name}`. Open [the run]({run['html_url']}) "
                          f"and choose *Review deployments*.{hints}\n\nUntil you approve or reject it, newer runs "
                          "for the same environment wait behind it."))
    return out


def main():
    from agent_cli import comment, pages, repo_api
    owner, failed = os.environ["GITHUB_REPOSITORY_OWNER"], False
    for run in repo_api("GET", "/actions/runs?status=waiting&per_page=100")["workflow_runs"]:
        try:
            pending = repo_api("GET", f"/actions/runs/{run['id']}/pending_deployments")
            if not any(p["reviewers"] for p in pending):
                continue
            pulls = [p["number"] for p in repo_api("GET", f"/commits/{run['head_sha']}/pulls")
                     if p["merge_commit_sha"] == run["head_sha"] or p["head"]["sha"] == run["head_sha"]]
            if not pulls:
                print(f"::warning::a run waits for approval and has no pull request: {run['html_url']}")
                continue
            ours = [c["body"] for c in pages(f"/issues/{pulls[0]}/comments") if c["user"]["id"] == BOT_ID]
            jobs = repo_api("GET", f"/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
            for mark, text in due(run, jobs, pending, ours):
                comment(pulls[0], f"{mark}\n@{owner} {text}")
                print(f"::notice::#{pulls[0]}: told about {run['html_url']}")
        except (OSError, KeyError, TypeError) as error:  # one odd run must not hide the others
            print(f"::error::{run['html_url']}: {type(error).__name__}: {error}")
            failed = True
    sys.exit(failed)


if __name__ == "__main__":
    main()
