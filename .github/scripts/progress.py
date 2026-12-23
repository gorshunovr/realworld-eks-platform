#!/usr/bin/env python3
"""Tells an issue where its change is, after the coding agent's pull request was merged.

    progress.py     used by promote.yml, which timer.py starts while such an issue is open; env WHY: what promote_gate.py decided

One comment per step, and the issue is closed when its change serves users:
    staging   staging runs a build that contains it
    passed    staging-verified succeeded; or failed: needs-human
    live      the site in production answers with a version that contains it
    late      merged 5 hours ago and still not live, whatever the reason: needs-human
The pure functions hold the rules.
"""
import datetime
import json
import os
import pathlib
import re
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import promote_gate  # noqa: E402
from gate_filter import BOT_ID  # noqa: E402

MERGED = re.compile(r"<!-- rwp-code:merged ([0-9a-f]{40}) -->")
LATE = 5  # hours; a normal way to production takes about three
SAID = re.compile(r"<!-- rwp-progress:(staging|passed|failed|live|late) ([0-9a-f]{40}) -->")


def read(comments):
    """(the commit of the newest merged change, when, the steps already told about it)"""
    bots = [c for c in comments if c["user"]["id"] == BOT_ID]
    ours = [c["body"] for c in bots]
    merged = [(m[1], c["created_at"]) for c in bots if (m := MERGED.match(c["body"]))]
    if not merged:
        return None, None, set()
    return *merged[-1], {m[1] for m in map(SAID.match, ours) if m and m[2] == merged[-1][0]}


def step(facts, said):
    """The step to tell now, or None. facts: live, staged (does production or staging run a
    version that contains the change), tested ("success", "failure" or None), hours since the merge."""
    if facts["live"]:
        return None if "live" in said else "live"
    if facts["hours"] > LATE and not said & {"late", "failed"}:
        return "late"
    if not facts["staged"]:
        return None
    if facts["tested"] in ("success", "failure"):
        now = "passed" if facts["tested"] == "success" else "failed"
        return None if now in said else now
    return None if said else "staging"


# ---------- I/O

def serving(host):
    """The commit production answers with ten times in a row, or None: during a canary
    only some requests reach the new version."""
    versions = set()
    try:
        for _ in range(10):
            with urllib.request.urlopen(f"https://{host}/api/version", timeout=10) as response:
                versions.add(str(json.loads(response.read())["version"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    version = versions.pop()
    return version if not versions and promote_gate.SHA.fullmatch(version) else None


def main():
    from agent_cli import comment, pages, repo_api, set_status
    env, repo, now = os.environ, ".", datetime.datetime.now(datetime.timezone.utc)
    run = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}"
    commit = promote_gate.git(repo, "log", "-1", "--format=%H", "--", *promote_gate.STAGING_FILES).strip()
    statuses = repo_api("GET", f"/commits/{commit}/statuses?per_page=100")  # newest first
    test = next((s for s in statuses if s["context"] == "staging-verified" and s["creator"]["id"] == BOT_ID), None)
    staging, production = promote_gate.staging_source(repo), serving(env["HOST"])

    def contains(source, change):
        return bool(source and promote_gate.SHA.fullmatch(source)) and promote_gate.is_ancestor(repo, change, source)

    issues = {i["number"]: i for label in ("agent:build", "code-task")
              for i in pages(f"/issues?state=open&labels={label}") if "pull_request" not in i}
    for number in issues:
        change, at, said = read(pages(f"/issues/{number}/comments"))
        if not change:
            continue
        what = step({"live": contains(production, change), "staged": contains(staging, change),
                    "tested": test and test["state"],
                    "hours": (now - promote_gate.parse_time(at)).total_seconds() / 3600}, said)
        if not what:
            continue
        text = {
            "staging": "**On its way to staging.** The images are built. Staging starts if it is down, then the tests run.",
            "passed": f"**Tested on staging.** Browser and load test passed ([run]({test and test['target_url']})). "
                      f"Production is next, by itself, after a time without incidents. Now: {env.get('WHY') or 'waiting'}.",
            "failed": f"**The tests on staging failed** ([run]({test and test['target_url']})). It does not go to production.",
            "live": f"**Live in production**, version `{(production or '')[:12]}` ({run}/commit/{change}). Closing this issue.",
            "late": f"**Merged 5 hours ago, but not live.** A build, staging, the promotion or the canary did not get through. "
                    f"Last decision about production: {env.get('WHY') or 'unknown'}. Look at [the runs]({run}/actions).",
        }[what]
        comment(number, f"<!-- rwp-progress:{what} {change} -->\n{text}")
        if what in ("staging", "passed"):
            set_status(number, "In review")
        if what == "live":
            repo_api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})
        elif what in ("failed", "late"):
            set_status(number, "Todo")
            repo_api("POST", f"/issues/{number}/labels", {"labels": ["needs-human"]})
            repo_api("POST", f"/issues/{number}/assignees", {"assignees": [env["GITHUB_REPOSITORY_OWNER"]]})
        print(f"::notice::#{number}: {what}")


if __name__ == "__main__":
    main()
