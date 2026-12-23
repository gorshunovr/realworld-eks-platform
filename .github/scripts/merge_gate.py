#!/usr/bin/env python3
"""May the coding agent's pull request merge itself? Deny by default.

    merge_gate.py paths BASE HEAD     exit 0 yes, 3 it waits for the owner (reason printed)
    merge_gate.py checks FILE         check runs of the head commit (REST); prints
                                      success, failure or pending
"""
import json
import pathlib
import re
import subprocess
import sys

ALLOWED = (
    r"(articles|cache|common|users)/([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.go",
    r"[A-Za-z0-9_-]+\.go",
    r"frontend/src/[A-Za-z0-9_./-]+",
    r"docs/(?!runbooks/|templates/)[A-Za-z0-9_./-]+\.md",  # runbooks steer the on-call agent
)
# Database schema and roles: a person decides (the same files actions.schema() compares).
# Helpers and setup that existing tests run through: changing them changes those tests.
NEEDS_OWNER = r"common/test_helpers\.go|common/testdb/.*|frontend/src/test-setup\.ts|migrate\.go|common/nullable\.go|([A-Za-z0-9_/-]*[/_])?models\.go|(.*/)?(AGENTS|CLAUDE)\.md"
TEST = r".*(_test\.go|\.spec\.ts|\.test\.ts)"
REQUIRED = ("app", "frontend", "terraform", "gitops", "security")
ACTIONS_APP = 15368  # the numeric id of the GitHub Actions app


def refusal(changes, added_text):
    """changes: (status, new file mode, path). added_text(path): content of a new file.
    None if the pull request may merge itself, else why it waits."""
    if not changes:
        return "it changes nothing"
    if len(changes) > 20:
        return "it changes more than 20 files"
    for status, mode, path in changes:
        if status not in ("A", "M", "D") or (status != "D" and mode != "100644"):
            return f"{path}: only plain files may be added, changed or removed"
        if ".." in path or re.fullmatch(NEEDS_OWNER, path) or not any(re.fullmatch(p, path) for p in ALLOWED):
            return f"{path} is not on the list of paths that merge alone"
        if re.fullmatch(TEST, path):
            if status != "A":
                return f"{path}: it changes or removes an existing test"
            # These can silence every other test of the package.
            if path.endswith(".go") and re.search(r"TestMain|\bfunc\s+init\b|\bExit\b|^\s*//go:|^\s*import\s+\.|^\s*\.\s*\"",
                                                  added_text(path), re.M):
                return f"{path}: a new test file that could stop or skip other tests"
        elif status == "A" and path.endswith(".go") and re.search(r'^\s*(import\s+)?"C"', added_text(path), re.M):
            return f"{path}: cgo"
    return None


def checks_state(runs):
    """"success" only if every required check has run by GitHub Actions and passed."""
    latest = {}
    for run in sorted(runs, key=lambda r: r["id"]):
        if run.get("app", {}).get("id") == ACTIONS_APP and run["name"] in REQUIRED:
            latest[run["name"]] = run
    if any(r["status"] == "completed" and r["conclusion"] != "success" for r in latest.values()):
        return "failure"
    if len(latest) == len(REQUIRED) and all(r["status"] == "completed" for r in latest.values()):
        return "success"
    return "pending"


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


if __name__ == "__main__":
    if sys.argv[1:2] == ["paths"] and len(sys.argv) == 4:
        base, head = git("merge-base", sys.argv[2], sys.argv[3]).strip(), sys.argv[3]
        fields = git("diff", "--raw", "--no-renames", "-z", base, head).split("\0")
        changes = [(meta.split()[4], meta.split()[1], path) for meta, path in zip(fields[::2], fields[1::2])]
        reason = refusal(changes, lambda path: git("show", f"{head}:{path}"))
        print(reason or "only application code, new tests and docs")
        sys.exit(3 if reason else 0)
    elif sys.argv[1:2] == ["checks"] and len(sys.argv) == 3:
        print(checks_state(json.loads(pathlib.Path(sys.argv[2]).read_text())["check_runs"]))
    else:
        sys.exit(__doc__)
