"""Alerts to incidents: one issue per environment, when to start the agent, and the record.
Pure functions; agent_cli.py does the I/O. Issues have the shape described in gate_filter.py.
"""
import datetime
import json
import re

from gate_filter import BUNDLE, REPORT, blocked, bundle_keys, is_bot

ALERT = "<!-- rwp-incident:alert -->"
RESOLVED = "<!-- rwp-incident:resolved -->"
TIME = "%Y-%m-%dT%H:%M:%SZ"


def parse_time(text):
    text = text if len(text) > 17 else text[:-1] + ":00Z"  # the bridge writes minutes
    return datetime.datetime.strptime(text, TIME).replace(tzinfo=datetime.timezone.utc)


def valid_alert(a, runbooks):
    """An index object, checked against a fixed shape before anything of it becomes public."""
    if not isinstance(a, dict):
        return None
    ok = (a.get("env") in ("staging", "prod") and re.fullmatch(r"[A-Za-z0-9_]{1,80}", str(a.get("alert")))
          and BUNDLE.match(str(a.get("bundle"))) and str(a["bundle"]).split("/")[1] == a["env"]
          and a.get("severity") in ("critical", "warning", "unknown")
          and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ", str(a.get("startsAt")))
          and a.get("state", "firing") in ("firing", "resolved"))
    if not ok:
        return None
    file = str(a.get("runbook", ""))
    file = file[len(runbooks):] if file.startswith(runbooks) else ""
    ends = str(a.get("endsAt", ""))
    return {"env": a["env"], "alert": a["alert"], "bundle": a["bundle"], "severity": a["severity"],
            "startsAt": a["startsAt"], "state": a.get("state", "firing"),
            "app": a["app"] if a.get("app") in ("api", "frontend") else "",
            "endsAt": ends if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ", ends) else "",
            "runbook": runbooks + file if re.fullmatch(r"[a-z0-9-]+\.md", file) else "none"}


def alert_lines(a):
    return (f"alert: {a['alert']}\nseverity: {a['severity']}\nstarted: {a['startsAt']}\n"
            f"runbook: {a['runbook']}\nbundle: {a['bundle']}\n")


def texts(issue):
    return [issue["body"] or ""] + [c["body"] for c in issue["comments"] if is_bot(c["author"])
                                    and c["body"].startswith(ALERT)]


def recorded(issue):
    return [key for text in texts(issue) for key in bundle_keys(text)]


def env_of(issue):
    keys = bundle_keys(issue["body"])
    return keys[0].split("/")[1] if keys else None


def route(env, alerts, issues, now, window_hours):
    """(issue number or None for a new one, reopen, new alerts) for one environment."""
    known = {key for issue in issues for key in recorded(issue)}
    window = datetime.timedelta(hours=window_hours)
    new = sorted((a for a in alerts if a["env"] == env and a["bundle"] not in known
                  and (a["state"] == "firing" or now - parse_time(a["startsAt"]) < window)),
                 key=lambda a: (a["startsAt"], a["bundle"]))
    if not new:
        return None, False, []
    mine = sorted((i for i in issues if env_of(i) == env), key=lambda i: i["created_at"])
    still_open = [i for i in mine if i["state"] == "OPEN"]
    if still_open:  # one open incident per environment, however old
        return still_open[-1]["number"], False, new
    if mine and now - parse_time(mine[-1]["created_at"]) < window:
        return mine[-1]["number"], True, new
    return None, False, new


def state(issue, alerts):
    """"firing", "resolved" or "unknown" (none of its alerts is in the index any more).
    Staging loses its index when it stops, so alerts from before that count as over."""
    by_key = {a["bundle"]: a["state"] for a in alerts}
    found = [by_key[key] for key in recorded(issue) if key in by_key]
    if "firing" in found:
        return "firing"
    return "resolved" if found and all(s == "resolved" for s in found) else "unknown"


def autostarts(issue, alerts, policy):
    keys = set(recorded(issue))
    return any(a["bundle"] in keys and a["state"] == "firing"
               and (a["severity"] in policy["autostart"]["severity"] or a["alert"] in policy["autostart"]["alerts"]
                    or (a.get("app") and a["alert"] in policy["autostart"]["alerts_about_our_apps"]))
               for a in alerts)


def should_dispatch(issue, alerts, policy, now, owner_id, busy):
    """Start the agent? busy: a run for this environment is queued, running or just ended.
    A run that is lost (GitHub keeps one pending run per group) is started again here."""
    if issue["state"] != "OPEN" or busy or blocked(issue, owner_id) or state(issue, alerts) != "firing":
        return False
    if env_of(issue) not in policy["environments"]:
        return False
    reports = [c["created_at"] for c in issue["comments"] if is_bot(c["author"]) and c["body"].startswith(REPORT)]
    if reports and now - parse_time(max(reports)) < datetime.timedelta(minutes=policy["settle_minutes"]):
        return False
    # An unanswered owner comment (its run was lost) starts it too.
    answered_late = "needs-human" in issue["labels"]
    return answered_late or autostarts(issue, alerts, policy)


def report_data(comment):
    try:
        return json.loads(comment["body"].split("\n", 1)[0][len(REPORT):].removesuffix(" -->"))
    except ValueError:
        return {}


def reason_of(comment):
    match = re.search(r"^(~{4,})text\n(.*?)\n\1$", comment["body"], re.M | re.S)
    return match[2] if match else ""


def record(template, issue, alerts, done, outcome, now):
    """Fills docs/templates/incident-record.md. Facts come from the script; the model's
    words only go into the fields the template marks as model text."""
    env = env_of(issue)
    mine = [a for a in alerts if a["bundle"] in set(recorded(issue))]
    reports = [c for c in issue["comments"] if is_bot(c["author"]) and c["body"].startswith(REPORT)]
    actions = [a for a in done if a["issue"] == issue["number"] and a["env"] == env]
    started = min((parse_time(a["startsAt"]) for a in mine), default=None)
    ended = max((parse_time(a["endsAt"]) for a in mine if a["endsAt"]), default=None)

    def minutes(end):
        return f"{int((end - started).total_seconds() // 60)} min" if started and end else "not known"

    lines = []
    for number, a in enumerate(actions):
        if number + 1 < len(actions):
            result = "not enough: another action followed"
        else:
            result = "alerts resolved" if outcome == "resolved by agent" else "not enough: handed over"
        lines.append(f"- {a['action']} {a['target']} -> `{a['value'][:19]}`, commit {a['commit'][:12]}: {result}")
    events = [(issue["created_at"], "issue opened")]
    events += [(a["startsAt"], f"alert {a['alert']} started") for a in mine]
    events += [(a["endsAt"], f"alert {a['alert']} resolved") for a in mine if a["endsAt"]]
    events += [(datetime.datetime.fromtimestamp(a["time"], datetime.timezone.utc).strftime(TIME),
                f"{a['action']} {a['target']}") for a in actions]
    events += [(c["created_at"], "agent report") for c in reports]
    data = [report_data(c) for c in reports]
    hypothesis = "\n\n".join(filter(None, (reason_of(c) for c in reports))) or "none"
    fields = {
        "number": str(issue["number"]),
        "environment": env,
        "summary": f"{', '.join(sorted({a['alert'] for a in mine})) or 'unknown alert'} in {env}: {outcome}, "
                   f"{len(actions)} action(s) by the agent",
        "alerts": "\n".join(f"- {a['alert']} ({a['severity']}), {a['startsAt']}, {a['state']}" for a in mine) or "- none",
        "timeline": "\n".join(f"- {when.strftime(TIME)} {what}"
                              for when, what in sorted((parse_time(w), x) for w, x in events)),
        "evidence": "\n".join(f"- {key}" for key in recorded(issue)) or "- none",
        # Indented, so the text cannot open headings or fields of its own.
        "hypothesis": "\n".join("    " + line for line in hypothesis.splitlines()),
        "actions": "\n".join(lines) or "- none",
        "outcome": outcome,
        "time_to_detect": minutes(parse_time(issue["created_at"])),
        "time_to_resolve": minutes(ended) if outcome.startswith("resolved") else "not resolved",
        "turns": str(sum(d.get("turns") or 0 for d in data)),
        "cost": f"{sum(d.get('cost_usd') or 0 for d in data):.2f}",
        "written": now.strftime(TIME),
    }
    # One pass, so a value that looks like a field is not filled again.
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: fields[m[1]], template)
    return f"records/{env}/{issue['created_at'][:10]}-issue-{issue['number']}.md", text
