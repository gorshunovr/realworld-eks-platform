#!/usr/bin/env python3
"""Which of the timer's checks have something to do? Used by timer.yml.

    timer.py     outputs staging=true|false and promote=true|false

What cannot be told counts as something to do: the workflow it starts decides again anyway.
"""
import datetime
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import actions  # noqa: E402
import progress  # noqa: E402
import promote_gate  # noqa: E402
import staging  # noqa: E402
import waiting  # noqa: E402


def differs():
    return any(promote_gate.differs("."))


def session_open():
    """A failed session waits for a person, and its own issue says so."""
    state = staging.parse(staging.sessions())
    return bool(state) and state["phase"] not in ("down", "failed")


def untested():
    """Would staging.yml start staging now?"""
    if not differs():
        return False
    state = staging.parse(staging.sessions())
    now = datetime.datetime.now(datetime.timezone.utc)
    return staging.automatic(state, staging.gather(), now)[0] == "up"


def notices():
    from agent_cli import pages
    return set(waiting.notices(pages(waiting.LIST)).values())


def tested():
    """(the newest staging commit, the time of its test result or "-")"""
    from agent_cli import repo_api
    commit = staging.newest()
    found = repo_api("GET", f"/commits/{commit}/statuses?per_page=100")  # newest first
    return commit, next((s["created_at"] for s in found if s["context"] == "staging-verified"), "-")


def new_result():
    """Is there a tested version for prod that the owner was not told about?"""
    if not differs():
        return False
    now = tested()
    return now[1] != "-" and now not in notices()


def notice_outdated():
    known = notices()
    return bool(known) and (not differs() or known != {tested()})


def promotion_open():
    """One that a run may merge. While the owner was told to promote, it is theirs to merge."""
    from agent_cli import pages
    if notices():
        return False
    return any(p["user"]["id"] == promote_gate.BOT_ID and p["head"]["ref"].startswith("promote/")
               for p in pages("/pulls?state=open"))


def in_prod(change):
    try:
        source = actions.source_of(".", "api", promote_gate.digest(".", "api", "prod"))
    except actions.Refused:
        return False
    return promote_gate.is_ancestor(".", change, source)


def change_on_its_way():
    """Does an open issue wait to hear where its merged change is? After "late" or "failed" it
    has been handed to the owner, and only the way to prod is still news."""
    from agent_cli import pages
    for label in ("agent:build", "code-task"):
        for issue in pages(f"/issues?state=open&labels={label}"):
            if "pull_request" in issue:
                continue
            change, _, said = progress.read(pages(f"/issues/{issue['number']}/comments"))
            if change and (not said & {"late", "failed"} or in_prod(change)):
                return True
    return False


def approval_waits():
    """Has a run begun to wait for a person? The timer's own runs wait for nobody. approvals.py
    tells the owner once, so 45 minutes leave enough attempts."""
    from agent_cli import repo_api
    recent = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=45)
    return any(p["reviewers"]
               for run in repo_api("GET", "/actions/runs?status=waiting&per_page=100")["workflow_runs"]
               if promote_gate.parse_time(run["updated_at"]) > recent
               for p in repo_api("GET", f"/actions/runs/{run['id']}/pending_deployments"))


REASONS = {
    "staging": {"a new version waits for its tests": untested, "a staging session is open": session_open},
    "promote": {"a tested version waits": new_result, "a promotion is open": promotion_open,
                "the notice to the owner is out of date": notice_outdated,
                "an issue waits for news of its change": change_on_its_way,
                "a run waits for approval": approval_waits},
}


def why(checks):
    """The first reason to start a workflow, or None."""
    for reason, check in checks.items():
        try:
            if check():
                return reason
        except Exception as error:  # noqa: BLE001  whatever it was: start the workflow
            return f"cannot tell whether {reason} ({type(error).__name__})"
    return None


def main():
    from agent_cli import output
    for name, checks in REASONS.items():
        reason = why(checks)
        print(f"::notice::{name}: {reason or 'nothing to do, not started'}")
        output(**{name: "true" if reason else "false"})


if __name__ == "__main__":
    main()
