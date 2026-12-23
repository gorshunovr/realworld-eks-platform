#!/usr/bin/env python3
"""Which of the timer's checks have something to do? Used by timer.yml.

    timer.py     outputs staging=true|false and promote=true|false

What cannot be told counts as something to do: the workflow it starts decides again anyway.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import progress  # noqa: E402
import promote_gate  # noqa: E402
import staging  # noqa: E402


def differs():
    return any(promote_gate.differs("."))


def session_open():
    state = staging.parse(staging.sessions())
    return bool(state) and state["phase"] != "down"


def promotion_open():
    from agent_cli import pages
    return any(p["user"]["id"] == promote_gate.BOT_ID and p["head"]["ref"].startswith("promote/")
               for p in pages("/pulls?state=open"))


def change_on_its_way():
    """Does an open issue wait to hear where its merged change is?"""
    from agent_cli import pages
    return any(progress.read(pages(f"/issues/{issue['number']}/comments"))[0]
               for label in ("agent:build", "code-task")
               for issue in pages(f"/issues?state=open&labels={label}") if "pull_request" not in issue)


def approval_waits():
    """Does a run wait for a person? The timer's own runs wait for nobody."""
    from agent_cli import repo_api
    return any(p["reviewers"]
               for run in repo_api("GET", "/actions/runs?status=waiting&per_page=100")["workflow_runs"]
               for p in repo_api("GET", f"/actions/runs/{run['id']}/pending_deployments"))


REASONS = {
    "staging": {"staging and prod differ": differs, "a staging session is open": session_open},
    "promote": {"staging and prod differ": differs, "a promotion is open": promotion_open,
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
