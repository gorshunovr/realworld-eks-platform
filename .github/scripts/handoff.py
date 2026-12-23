"""From the on-call agent to the coding agent. A plain script, no model.

The on-call agent reads logs, so everything it writes may be steered by a stranger. The
coding agent writes code, so none of that may reach it. After a rollback, incidents.yml
opens a task made ONLY of the values below, each checked against a fixed set or against
git. The task text is rendered from those values; a body that differs by one character is
refused. No free text from a model, a log, an alert annotation or a person goes in.
"""
import pathlib
import re
import subprocess

import actions
from promote_gate import BUILD_PATHS, SHA

RULES = "gitops/platform/monitoring/files/rules.yaml"
STARTED = "<!-- rwp-code:started -->"
MERGED = re.compile(r"<!-- rwp-code:merged ([0-9a-f]{40}) -->")
FIELDS = ("incident", "alert", "environment", "app", "bad", "good")
FILE = re.compile(r"[A-Za-z0-9_.\[\]-]+(/[A-Za-z0-9_.\[\]-]+)*")


class Refused(Exception):
    pass


def alert_names(repo):
    return set(re.findall(r"^\s*- alert: ([A-Za-z0-9_]+)$", pathlib.Path(repo, RULES).read_text(), re.M))


def is_ancestor(repo, old, new):
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", old, new],
                          capture_output=True).returncode == 0


def check(values, repo):
    """values: strings for FIELDS. Raises Refused unless every one is from its set."""
    if set(values) != set(FIELDS):
        raise Refused("wrong fields")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", values["incident"]):
        raise Refused("bad incident number")
    if values["alert"] not in alert_names(repo):
        raise Refused("unknown alert")
    if values["environment"] not in ("staging", "prod"):
        raise Refused("unknown environment")
    if values["app"] not in actions.APPS:
        raise Refused("unknown app")
    for name in ("bad", "good"):
        if not SHA.fullmatch(values[name]) or not is_ancestor(repo, values[name], "HEAD"):
            raise Refused(f"the {name} commit is not on main")
    if values["bad"] == values["good"] or not is_ancestor(repo, values["good"], values["bad"]):
        raise Refused("the good release is not older than the bad one")
    return values


def changed_files(repo, good, bad):
    names = actions.git(repo, "diff", "--name-only", "--no-renames", good, bad, "--", *BUILD_PATHS).splitlines()
    return [n for n in names if FILE.fullmatch(n) and len(n) <= 200][:50]


def render(values, repo):
    check(values, repo)
    files = "".join(f"- {name}\n" for name in changed_files(repo, values["good"], values["bad"])) or "- none\n"
    fields = "".join(f"{name}: {values[name]}\n" for name in FIELDS)
    return ("<!-- rwp-code:task -->\n"
            "Coding task, written by a script after the on-call agent rolled a release back. "
            "The defect is between the good and the bad commit.\n\n"
            f"{fields}\nchanged files:\n{files}")


def parse(body, repo):
    """The values of a task issue, if its body is exactly what render() would write."""
    text = (body or "").replace("\r\n", "\n")
    values = {}
    for name in FIELDS:
        found = re.findall(rf"^{name}: ([A-Za-z0-9_]{{1,80}})$", text, re.M)
        if len(found) != 1:
            raise Refused(f"no single {name} line")
        values[name] = found[0]
    if render(values, repo).strip() != text.strip():
        raise Refused("the task text was changed")
    return values


def from_rollback(repo, rollback, incident_body):
    """The values for one rollback (actions.history) of an incident issue the bot wrote."""
    alert = re.search(r"^alert: ([A-Za-z0-9_]{1,80})$", incident_body or "", re.M)
    try:
        bad = actions.source_of(repo, rollback["target"], rollback["from"])
        good = actions.source_of(repo, rollback["target"], rollback["value"])
    except actions.Refused as refused:
        raise Refused(str(refused)) from None
    return check({"incident": str(rollback["issue"]), "alert": alert[1] if alert else "", "bad": bad, "good": good,
                  "environment": rollback["env"], "app": rollback["target"]}, repo)
