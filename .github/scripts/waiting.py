#!/usr/bin/env python3
"""One issue tells the owner that production waits for them. Used by promote.yml.

    waiting.py     env DECISION, WHY, COMMIT, VERIFIED: what promote_gate.py decided

promote_gate.py says "waits" when time alone changes nothing, and promote.yml when the checks
of a promotion failed three times. Then this opens one issue, and
timer.py starts no more runs for that state. The first line of the issue holds the state:
<!-- rwp-promotion:waits COMMIT VERIFIED -->, the staging commit and the time of its test
result ("-" without one). A new version or a new test result makes the issue out of date; the
next automatic run then closes it, or replaces it if production still waits.
"""
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gate_filter import BOT_ID  # noqa: E402

MARK = re.compile(r"<!-- rwp-promotion:waits ([0-9a-f]{40}) (\S+) -->")
LIST = "/issues?state=open&labels=needs-human&creator=github-actions%5Bbot%5D"


def notices(issues):
    """{issue number: (commit, verified)} of our open notices."""
    return {i["number"]: found.groups() for i in issues
            if i["user"]["id"] == BOT_ID and "pull_request" not in i and (found := MARK.match(i["body"] or ""))}


def text(state, why, repository, owner):
    page = f"https://github.com/{repository}/actions/workflows"
    return (f"<!-- rwp-promotion:waits {state[0]} {state[1]} -->\n"
            f"@{owner} Staging has a version that production does not have, and it does not go there by itself.\n\n"
            f"**Why:** {why}.\n\n**What you can do:**\n"
            f"- if its tests on staging passed: run [Promote to prod]({page}/promote.yml) by hand, leave *automatic* off, "
            "and merge its pull request; the canary still checks it\n"
            "- if a check of that pull request failed: run the check again, then merge\n"
            f"- if they failed or are in doubt: run [Staging verify]({page}/staging-verify.yml) again while staging is up\n"
            "- or do nothing: the next version on staging starts over\n\n"
            "Until then no workflow runs for it. This issue closes by itself.")


def main():
    from agent_cli import comment, pages, repo_api, set_status
    decision, state = os.environ["DECISION"], (os.environ["COMMIT"], os.environ["VERIFIED"] or "-")
    if decision not in ("go", "blocked", "nothing", "waits"):
        sys.exit("promote_gate.py gave no decision")
    known = notices(pages(LIST))
    for number, old in known.items():
        if decision != "waits" or old != state:
            comment(number, "Out of date: staging or production has changed since. Closing.")
            repo_api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})
    if decision == "waits" and state not in known.values():
        owner = os.environ["GITHUB_REPOSITORY_OWNER"]
        made = repo_api("POST", "/issues", {
            "title": "Production waits for you", "labels": ["needs-human"], "assignees": [owner],
            "body": text(state, os.environ["WHY"], os.environ["GITHUB_REPOSITORY"], owner)})
        set_status(made["number"], "Todo")
        print(f"::notice::opened #{made['number']}")


if __name__ == "__main__":
    main()
