#!/usr/bin/env python3
"""When staging starts and stops. Used by staging.yml; the others only ask whether it is up.

    staging.py up        prints true or false
    staging.py decide    ACTION=up|down|auto: outputs do=up|down or nothing, notes it in the issue
    staging.py record    DID=up|down, RESULT=success|...: notes how it ended

The state is one issue our bot opens per session, label "staging". The first line of its
body holds it: <!-- rwp-staging:PHASE MODE TIME COMMIT -->. The pure functions hold the rules.
"""
import datetime
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import promote_gate  # noqa: E402
from gate_filter import BOT_ID  # noqa: E402

MARK = re.compile(r"<!-- rwp-staging:(starting|up|stopping|failed|down) (manual|auto) (\S+Z) ([0-9a-f]{40}|-) -->")
WORKERS = {".github/workflows/agent.yml": "an agent", ".github/workflows/build.yml": "a build",
           ".github/workflows/staging-verify.yml": "the staging test"}
STUCK, UNTESTED, UNPROMOTED, IDLE = (datetime.timedelta(minutes=m) for m in (180, 120, 240, 30))


def parse(issues):
    """The newest session: {number, phase, mode, at, commit, body, status}, or None."""
    ours = [i for i in issues if (i.get("user") or {}).get("id") == BOT_ID and "pull_request" not in i]
    for issue in sorted(ours, key=lambda i: -i["number"]):
        found = MARK.match(issue["body"] or "")
        if found:
            phase = found[1] if issue["state"] == "open" else "down"
            return {"number": issue["number"], "phase": phase, "mode": found[2],
                    "at": promote_gate.parse_time(found[3]), "commit": found[4], "body": issue["body"],
                    "status": (issue.get("status") or {}).get("name")}
    return None


def automatic(state, facts, now):
    """("up"|"down"|"stuck"|"", why). facts: commit (newest staging commit), committed (its time),
    differs (from prod), testable (a build of ours, not a rollback), verified ({state, at} or
    None), working (names of what runs: an agent, a build, a test), incident (one of staging is open)."""
    phase = state["phase"] if state else "down"
    untested = facts["differs"] and facts["testable"] and facts["verified"] is None
    if phase == "down":
        if untested and not facts["working"] and not (state and state["commit"] == facts["commit"]):
            return "up", "a new version waits for its tests"
        return "", "nothing to test"
    if phase in ("starting", "stopping"):
        return ("stuck", f"still {phase} after 3 hours") if now - state["at"] > STUCK else ("", phase)
    if phase == "failed":
        return "", "the last start or stop failed; a person decides"
    if state["mode"] == "manual":
        return "", "started by hand, so it is stopped by hand"
    if facts["working"]:
        return "", f"{' and '.join(facts['working'])} is running"
    if facts["incident"]:
        return "", "an incident is open"
    quiet = now - max([state["at"], facts["committed"]] + ([facts["verified"]["at"]] if facts["verified"] else []))
    if untested and quiet < UNTESTED:
        return "", "waiting for the tests"
    if facts["differs"] and facts["verified"] and facts["verified"]["state"] == "success" and quiet < UNPROMOTED:
        return "", "waiting for the promotion"
    if quiet < IDLE:
        return "", "used less than 30 minutes ago"
    return "down", "nothing needs it"


def by_hand(action, state, working=()):
    """("up"|"down"|"keep"|"refuse", why)"""
    phase = state["phase"] if state else "down"
    if phase in ("starting", "stopping"):
        return "refuse", f"staging is {phase}; try again when that has ended"
    if action == "up" and phase == "up":
        return "keep", "already up; from now on it stays until you stop it"
    if action == "down" and working:
        return "refuse", f"{' and '.join(working)} is running; wait for it or cancel it, then try again"
    return action, "asked by hand"


# ---------- I/O

def sessions():
    from agent_cli import repo_api
    return repo_api("GET", "/issues?state=all&labels=staging&per_page=20&creator=github-actions%5Bbot%5D")


def is_up():
    """STAGING_UP=true is for an operator who built it from a laptop."""
    if os.environ.get("STAGING_UP") == "true":
        return True
    state = parse(sessions())
    return bool(state) and state["phase"] == "up"


def body(phase, mode, commit, at=None, why=""):
    at = (at or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    how = ("Started by hand. It stays up until someone runs **Actions > Staging > down**." if mode == "manual" else
           "Started by itself to test a new version. It stops by itself when nothing needs it.")
    stays = f"**Can it stop now?** No: {why}.\n\n" if why else ""
    return (f"<!-- rwp-staging:{phase} {mode} {at} {commit} -->\nStaging: **{phase}**, since {at}.\n\n{stays}{how}\n\n"
            "`.github/workflows/staging.yml` keeps this issue. Please don't edit or close it.")


def say(number, text):
    from agent_cli import repo_api
    repo_api("POST", f"/issues/{number}/comments", {"body": text})


def change(state, phase, mode, commit, text):
    """Write the new phase. A session begins with "starting" and ends with "down"."""
    from agent_cli import repo_api, set_status
    if not state or state["phase"] == "down":
        state = repo_api("POST", "/issues", {"title": "Staging session", "labels": ["staging"],
                                              "body": body(phase, mode, commit)})
    else:
        done = {"state": "closed"} if phase == "down" else {}
        repo_api("PATCH", f"/issues/{state['number']}", {"body": body(phase, mode, commit), **done})
    say(state["number"], text)
    if phase != "down":
        set_status(state["number"], "Todo" if phase == "failed" else "In progress")
    if phase == "failed":
        repo_api("POST", f"/issues/{state['number']}/labels", {"labels": ["needs-human"]})
        repo_api("POST", f"/issues/{state['number']}/assignees", {"assignees": [os.environ["GITHUB_REPOSITORY_OWNER"]]})


def explain(state, why):
    """Show in the issue why staging stays up. The state itself does not change."""
    from agent_cli import repo_api, set_status
    if state["phase"] == "up" and state["status"] != "In progress":
        set_status(state["number"], "In progress")
    text = body(state["phase"], state["mode"], state["commit"], state["at"], why)
    if text != state["body"].replace("\r\n", "\n"):
        repo_api("PATCH", f"/issues/{state['number']}", {"body": text})


def working():
    from agent_cli import repo_api
    paths = {r["path"].split("@")[0] for wanted in ("in_progress", "queued") for r in
             repo_api("GET", f"/actions/runs?status={wanted}&per_page=100")["workflow_runs"]}
    return [name for path, name in WORKERS.items() if path in paths]


def newest():
    return promote_gate.git(".", "log", "-1", "--format=%H", "--", *promote_gate.STAGING_FILES).strip()


def gather():
    from agent_cli import pages, repo_api
    commit = newest()
    statuses = repo_api("GET", f"/commits/{commit}/statuses?per_page=100")  # newest first
    status = next((s for s in statuses if s["context"] == "staging-verified" and s["creator"]["id"] == BOT_ID), None)
    incidents = pages("/issues?state=open&labels=incident,env:staging&creator=github-actions%5Bbot%5D")
    return {
        "commit": commit,
        "committed": promote_gate.parse_time(promote_gate.git(".", "log", "-1", "--format=%cI", commit).strip()),
        "differs": any(promote_gate.differs(".")),
        "testable": bool(promote_gate.SHA.fullmatch(promote_gate.staging_source("."))),
        "verified": status and {"state": status["state"], "at": promote_gate.parse_time(status["created_at"])},
        "working": working(),
        "incident": bool(incidents),
    }


def main_decide():
    from agent_cli import output
    action, state, now = os.environ["ACTION"], parse(sessions()), datetime.datetime.now(datetime.timezone.utc)
    if os.environ.get("STAGING_UP") == "true":
        return print("::notice::STAGING_UP is true: an operator runs staging, this workflow leaves it alone")
    mode = "manual"
    if action == "auto":
        do, why = automatic(state, gather(), now)
        mode = state["mode"] if state and do == "down" else "auto"
        if state and state["phase"] == "up" and not do:
            explain(state, why)
    else:
        do, why = by_hand(action, state, working() if action == "down" else ())
    print(f"::notice::{do or 'nothing to do'}: {why}")
    if do == "refuse":
        sys.exit(1)
    if do == "keep":
        change(state, "up", "manual", newest(), "From now on staging stays up until someone stops it.")
    elif do == "stuck":
        change(state, "failed", state["mode"], state["commit"], f"Staging is {why}. Look at the last run of staging.yml.")
    elif do:
        run = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
        change(state, "starting" if do == "up" else "stopping", mode, newest(),
               f"Going {do}: {why}. This takes about {40 if do == 'up' else 30} minutes: {run}")
        output(do=do)


def main_record():
    state, did = parse(sessions()), os.environ["DID"]
    if os.environ["RESULT"] != "success":
        return change(state, "failed", state["mode"], state["commit"],
                      f"Going {did} did not finish, and part of staging may exist and cost money. "
                      "Run **Actions > Staging** again: **down** cleans up, **up** continues.")
    if did == "up":
        change(state, "up", state["mode"], state["commit"], "Staging is up and healthy. The tests start now.")
    else:
        change(state, "down", state["mode"], state["commit"], "Staging is gone. Only the last two database snapshots stay.")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command == "up":
        print(str(is_up()).lower())
    elif command in ("decide", "record"):
        {"decide": main_decide, "record": main_record}[command]()
    else:
        sys.exit(__doc__)
