"""Database backup and restore on the owner's request. The model only names an operation;
everything here is deterministic. Pure functions; agent_cli.py does the I/O.

An operation is one file, gitops/apps/api/operations/<env>.yaml, that the api chart turns
into a Job. The workflow writes it, waits for the Job's report in the backup bucket, and
empties it again.
"""
import datetime
import json
import re

from gate_filter import is_owner, trusted

MARKER = "<!-- rwp-op:"  # first line of our comments about an operation
ENVS = {"staging": r"\bstaging\b", "prod": r"\bprod(uction)?\b"}
SOURCES = ("latest-dump", "before-last-restore", "point-in-time")
KEYS = {"operation", "env", "source", "time"}
EMPTY = "# No database operation is running. agent.yml writes here (docs/runbooks/backup.md).\n"


class Refused(Exception):
    """Nothing is done; the text is shown in the issue."""


def path(env):
    return f"gitops/apps/api/operations/{env}.yaml"


def parse(text, now):
    """Strict JSON with exactly the four keys."""
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\n(.*)\n```", text, re.S)
    try:
        d = json.loads(fenced[1] if fenced else text)
    except (ValueError, RecursionError):
        raise Refused("the answer is not JSON") from None
    if not isinstance(d, dict) or set(d) != KEYS:
        raise Refused("the answer must have exactly the keys operation, env, source, time")
    if d["operation"] not in ("backup", "restore"):
        raise Refused("unknown operation")
    if d["env"] not in ("staging", "prod"):
        raise Refused("unknown environment")
    if d["operation"] == "backup":
        if d["source"] is not None or d["time"] is not None:
            raise Refused("a backup takes no source and no time")
        return d
    if d["source"] not in SOURCES:
        raise Refused("unknown source")
    if d["source"] != "point-in-time":
        if d["time"] is not None:
            raise Refused("only point-in-time takes a time")
        return d
    if not isinstance(d["time"], str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?Z", d["time"]):
        raise Refused("the time must look like 2026-01-02T03:04Z")
    try:
        when = datetime.datetime.fromisoformat(d["time"].replace("Z", "+00:00"))
    except ValueError:
        raise Refused("no such time") from None
    if when >= now:
        raise Refused("the time is not in the past")
    return d


def forbidden(issue, owner_id, cutoff):
    """Why this issue may never lead to a backup or restore, or None."""
    if not is_owner(issue["author"], owner_id):
        return "only an issue the owner opened may ask for a database operation"
    if {"incident", "code-task"} & set(issue["labels"]):
        return "an incident or a task made from one never leads to a database operation"
    if not trusted(issue, owner_id, cutoff):
        return "the issue text was changed by someone else or after the trigger"
    return None


def check(decision, issue, owner_id, cutoff, up, restore_envs):
    """Raises Refused unless this decision may run now."""
    reason = forbidden(issue, owner_id, cutoff)
    if reason:
        raise Refused(reason)
    env = decision["env"]
    # The model may not choose an environment the owner never named.
    said = " ".join([issue["title"], issue["body"] or ""] + [
        c["body"] for c in issue["comments"] if is_owner(c["author"], owner_id) and trusted(c, owner_id, cutoff)])
    if not re.search(ENVS[env], said, re.I):
        raise Refused(f"the owner's text does not name {env}")
    if env not in up:
        raise Refused(f"{env} is down")
    if decision["operation"] == "restore" and env not in restore_envs:
        raise Refused(f"restores in {env} are not switched on (repository variable RESTORE_ENVS)")
    # One per issue: a later "thanks" must not restore again.
    if any(c["body"].startswith(MARKER) for c in issue["comments"] if (c["author"] or {}).get("type") == "Bot"):
        raise Refused("this issue already had its operation; open a new issue for another one")


def render(decision, issue, now):
    """(operation id, content of the operations file)."""
    ident = f"{now:%Y%m%d%H%M%S}-{int(issue)}"
    lines = ["# Written by agent.yml; emptied when the operation ends.", f'id: "{ident}"',
             f"type: {decision['operation']}", f"source: {decision['source'] or 'none'}",
             f"requested: {int(now.timestamp())}"]
    return ident, "\n".join(lines) + "\n"


def running(content):
    """True if the operations file holds an operation."""
    return any(line.strip() and not line.startswith("#") for line in content.splitlines())


def span(seconds):
    s = max(0, int(seconds))
    return f"{s // 3600} h {s % 3600 // 60} min" if s >= 3600 else f"{s // 60} min {s % 60} s"


def describe(report, decision, requested):
    """The result comment, from the Job's report (numbers and keys only)."""
    def when(text):
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))

    def key(text):
        if not re.fullmatch(r"(postgres|pre-restore)/[0-9A-Za-z/-]{1,80}\.dump", str(text)):
            raise Refused("the report has an unexpected shape")
        return text

    try:
        if decision["operation"] == "backup":
            return f"Backup taken: `{key(report['dump'])}`, {int(report['bytes'])} bytes, at {when(report['time']):%H:%M:%S} UTC."
        rows = "\n".join(f"| {t} | {int(b)} | {int(a)} |" for t, (b, a) in sorted(report["tables"].items())
                         if re.fullmatch(r"public\.[a-z_]{1,63}", t))
        return (f"Restored from `{key(report['source'])}`.\n\n"
                f"- data age when requested: {span((requested - when(report['source_time'])).total_seconds())}\n"
                f"- writes stopped {when(report['stopped_at']):%H:%M:%S}, restore committed "
                f"{when(report['restored_at']):%H:%M:%S} UTC\n"
                f"- to undo: a new issue asking to restore {decision['env']} to the state before the last restore "
                f"(`{key(report['safety'])}`, kept 7 days)\n\n"
                f"| Table | Rows before | Rows after |\n|---|---|---|\n{rows}")
    except (KeyError, TypeError, ValueError):
        raise Refused("the report has an unexpected shape") from None
