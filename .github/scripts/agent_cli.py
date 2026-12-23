#!/usr/bin/env python3
"""The I/O around gate_filter.py, actions.py and incidents.py, for agent.yml and incidents.yml.

    agent_cli.py gate       may this event start the agent, and what may the model read
    agent_cli.py act        check the model's decision, commit it to main, report it
    agent_cli.py finish     hand over after a failed run; write the record on handover
    agent_cli.py incidents  route alerts to issues, resolve, start the agent
    agent_cli.py op-start   check a backup or restore the model named, commit it
    agent_cli.py op-finish  remove it again and report

Run with `python3 -I -B` from the root of a checkout of main.
"""
import base64
import datetime
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / ".github/scripts"), str(ROOT / "gitops/platform/monitoring/files")]

import actions  # noqa: E402
import gate_filter  # noqa: E402
import handoff  # noqa: E402
import incidents  # noqa: E402
import operations  # noqa: E402
import promote_gate  # noqa: E402
import staging  # noqa: E402
from redact import findings  # noqa: E402

POLICY = json.loads((ROOT / ".github/scripts/agent-policy.json").read_text())
TEMPLATE = ROOT / "docs/templates/incident-record.md"


def env(name, default=""):
    return os.environ.get(name, default)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def output(**values):
    with open(env("GITHUB_OUTPUT", os.devnull), "a") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def b64(text):
    return base64.b64encode(text.encode()).decode()


def note(text):
    print(f"::notice::{text}")


# ---------- GitHub

def api(method, path, body=None):
    url = path if path.startswith("https://") else f"{env('GITHUB_API_URL', 'https://api.github.com')}{path}"
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), method=method, headers={
        "Authorization": f"Bearer {env('GITHUB_TOKEN')}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read()
    return json.loads(data) if data else None


def repo_api(method, path, body=None):
    return api(method, f"/repos/{env('GITHUB_REPOSITORY')}{path}", body)


def pages(path):
    out, page = [], 1
    while True:
        batch = repo_api("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) {
    number title body state createdAt lastEditedAt author { ...A } editor { ...A }
    labels(first: 50) { nodes { name } }
    comments(last: 100) { nodes { author { ...A } body createdAt lastEditedAt editor { ...A } } }
    timelineItems(last: 100, itemTypes: [LABELED_EVENT, RENAMED_TITLE_EVENT]) { nodes {
      __typename
      ... on LabeledEvent { actor { ...A } label { name } createdAt }
      ... on RenamedTitleEvent { actor { ...A } createdAt } } } } }
}
fragment A on Actor { __typename ... on User { databaseId } ... on Bot { databaseId } }
"""


def person(node):
    return {"id": node.get("databaseId"), "type": node["__typename"]} if node else None


def text_item(node):
    return {"author": person(node["author"]), "body": node["body"], "created_at": node["createdAt"],
            "edited_at": node["lastEditedAt"], "editor": person(node["editor"])}


def fetch_issue(number):
    """The issue with who wrote and last edited every text (GraphQL)."""
    owner, name = env("GITHUB_REPOSITORY").split("/")
    answer = api("POST", env("GITHUB_GRAPHQL_URL", "https://api.github.com/graphql"),
                 {"query": QUERY, "variables": {"owner": owner, "name": name, "number": number}})
    if answer.get("errors"):
        raise RuntimeError("GraphQL query failed")
    node = answer["data"]["repository"]["issue"]
    events = node["timelineItems"]["nodes"]
    return {
        **text_item(node), "number": node["number"], "title": node["title"], "state": node["state"],
        "labels": [label["name"] for label in node["labels"]["nodes"]],
        "comments": [text_item(c) for c in node["comments"]["nodes"]],
        "labeled": [{"actor": person(e["actor"]), "label": e["label"]["name"], "at": e["createdAt"]}
                    for e in events if e["__typename"] == "LabeledEvent"],
        "renamed": [{"actor": person(e["actor"]), "at": e["createdAt"]}
                    for e in events if e["__typename"] == "RenamedTitleEvent"],
    }


def rest_issue(issue, comments):
    """The same shape from REST, for incidents.py (which needs no edit history)."""
    who = lambda u: {"id": u["id"], "type": u["type"]} if u else None  # noqa: E731
    return {"number": issue["number"], "title": issue["title"], "body": issue["body"] or "",
            "state": issue["state"].upper(), "created_at": issue["created_at"], "author": who(issue["user"]),
            "labels": [label["name"] for label in issue["labels"]],
            "comments": [{"author": who(c["user"]), "body": c["body"], "created_at": c["created_at"]}
                         for c in comments]}


def load_issue(number):
    return rest_issue(repo_api("GET", f"/issues/{number}"), pages(f"/issues/{number}/comments"))


def comment(number, body):
    repo_api("POST", f"/issues/{number}/comments", {"body": body})


def unlabel(number, label):
    try:
        repo_api("DELETE", f"/issues/{number}/labels/{urllib.parse.quote(label)}")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise


def set_status(number, status):
    """The issue's own status in GitHub (Todo: waits for a
    person; In progress: a workflow or agent is on it; In review: to be checked). Closing
    sets "Done".
    Only for open issues: a status can reopen a closed one. The API is a preview, so a
    failure is only noted."""
    try:
        now_is = (repo_api("PATCH", f"/issues/{number}", {"status": status}).get("status") or {}).get("name")
        print(f"::notice::#{number}: status {now_is}" + ("" if now_is == status else f", not {status}"))
    except (OSError, AttributeError) as error:
        print(f"::warning::#{number}: status not set: {error}")


def fence(text):
    """A code block: model text must not mention people or load remote images."""
    longest = max((len(run) for run in re.findall(r"~+", text)), default=0)
    mark = "~" * max(4, longest + 1)
    return f"{mark}text\n{text}\n{mark}"


def number_of(name):
    """A count from the model step; empty or "null" when that step failed."""
    try:
        return float(env(name))
    except ValueError:
        return 0.0


def report(number, text, handover=False, **data):
    owner = env("GITHUB_REPOSITORY_OWNER")
    data.update(run=env("GITHUB_RUN_ID"), turns=int(number_of("TURNS")), cost_usd=number_of("COST"))
    tail = f"\n\n@{owner} this needs a person. The agent waits for your comment." if handover else ""
    comment(number, f"{gate_filter.REPORT}{json.dumps(data)} -->\n{text}{tail}")
    if handover:
        repo_api("POST", f"/issues/{number}/labels", {"labels": ["needs-human"]})
        repo_api("POST", f"/issues/{number}/assignees", {"assignees": [owner]})
        set_status(number, "Todo")


# ---------- gate

def gate():
    if env("AGENT_ENABLED") != "true":
        return note("AGENT_ENABLED is not 'true'; nothing to do")
    event = json.loads(pathlib.Path(env("GITHUB_EVENT_PATH")).read_text())
    name, owner_id = env("GITHUB_EVENT_NAME"), int(env("OWNER_ID"))
    inputs = event.get("inputs") or {}
    number = int(inputs["issue"]) if name == "workflow_dispatch" else event["issue"]["number"]
    if name == "issue_comment":
        cutoff = event["comment"]["created_at"]
    elif name == "issues":
        cutoff = event["issue"]["updated_at"]
    else:
        cutoff = now().strftime(incidents.TIME)
    issue = fetch_issue(number)
    mode, why = gate_filter.qualify(issue, owner_id, name, event["sender"]["id"], cutoff,
                                    (event.get("label") or {}).get("name"))
    if mode == "refused":
        comment(number, f"Not started: {why}.")
        return note(why)
    if not mode:
        return note(f"not started: {why}")
    environment = gate_filter.incident_env(issue, owner_id, cutoff) or ""
    task = None
    if gate_filter.code_task(issue):
        # At most one run per task; its values are checked again, and only they are used.
        if any(gate_filter.is_bot(c["author"]) and c["body"].startswith(handoff.STARTED) for c in issue["comments"]):
            return note("this coding task already had its run")
        try:
            task = handoff.parse(issue["body"], ROOT)
        except handoff.Refused as refused:
            comment(number, f"<!-- rwp-agent:refused -->\nNot started: {refused}.")
            return note(str(refused))
    if name == "workflow_dispatch":
        # The dispatch input picks the concurrency group, so it must be the issue's.
        if inputs.get("environment") != ("code" if task else environment):
            sys.exit("the environment input does not match the issue")
        if gate_filter.blocked(issue, owner_id):
            return note("handed over; waiting for the owner's comment")
    done = actions.history(ROOT)
    if mode == "incident":
        wait = actions.settling(done, environment, time.time(), POLICY["settle_minutes"])
        if wait:
            return note(f"the last action in {environment} is still settling ({int(wait)} s)")
        if "needs-human" in issue["labels"]:
            unlabel(number, "needs-human")
    if task:  # nothing of the issue but its checked values
        text = handoff.render(task, ROOT)
        comment(number, f"{handoff.STARTED}\nThe coding agent is working on this, once.")
    else:
        text = gate_filter.model_text(issue, owner_id, cutoff)
    mine =[f"- {a['action']} {a['target']} -> {a['value'][:19]} (commit {a['commit'][:12]})"
            for a in done if a["issue"] == number]
    if environment:
        text += "\nActions already taken in this incident:\n" + ("\n".join(mine) or "- none") + "\n"
    bundles = []
    for item in [issue, *issue["comments"]] if gate_filter.reads_evidence(mode) else []:
        if gate_filter.is_bot(item["author"]) and gate_filter.trusted(item, owner_id, cutoff) and (
                item is issue or item["body"].startswith(incidents.ALERT)):
            bundles += [k for k in gate_filter.bundle_keys(item["body"]) if k.split("/")[1] == environment]
    bundles = bundles[:1] + bundles[1:][-3:]
    trace_env = environment or ("prod" if env("PROD_UP") == "true" else "staging" if staging.is_up() else "")
    # May this run name a database operation? Checked again before anything happens.
    ops = "true" if mode == "build" and not operations.forbidden(issue, owner_id, cutoff) else ""
    if issue["state"] == "OPEN":
        set_status(number, "In progress")
    output(go="true", mode=mode, issue=number, env=environment, trace_env=trace_env,
           bundles=" ".join(bundles), input=b64(text), ops=ops, cutoff=cutoff,
           good=task["good"] if task else "", bad=task["bad"] if task else "")


# ---------- act

def act():
    number, environment = int(env("ISSUE")), env("ENVIRONMENT")
    if env("AGENT_ENABLED") != "true":
        return note("AGENT_ENABLED is not 'true'")
    issue = load_issue(number)
    if issue["state"] != "OPEN":
        return note("the incident was closed during the run")
    answer = base64.b64decode(env("RESULT")).decode(errors="replace")
    try:
        decision = actions.parse_decision(answer)
    except actions.Refused as refused:
        return report(number, f"No action: {refused}.", handover=True, action="none")
    reason = decision["reason"][:600]
    found = findings(reason, loose=True)
    if found:
        reason = f"(withheld: it looks like it contains {', '.join(found)})"
    why = f"Why (model text, written from untrusted evidence):\n\n{fence(reason)}"
    wanted = " ".join(str(decision[k]) for k in ("action", "target", "value") if decision[k] is not None)
    if environment not in env("AGENT_ACT_ENVS").split():
        return report(number, f"Plan only, the agent may not act in {environment}. Proposed: **{wanted}**.\n\n{why}",
                      handover=True, action="none")
    for _ in range(5):
        actions.git(ROOT, "fetch", "-q", "origin", "main")
        actions.git(ROOT, "reset", "-q", "--hard", "origin/main")
        if decision["target"] and actions.git(ROOT, "diff", "--name-only", env("SEEN_SHA"), "HEAD", "--",
                                              actions.envs_file(decision["target"], environment)):
            return report(number, "No action: the deployment changed while the model was looking at it. "
                          "The next run looks again.", action="deferred")
        if operations.running((ROOT / operations.path(environment)).read_text()):
            return report(number, "No action: a database operation is running.", action="deferred")
        if actions.settling(actions.history(ROOT), environment, time.time(), POLICY["settle_minutes"]):
            return report(number, "No action: an earlier action is still settling.", action="deferred")
        try:
            change = actions.plan(ROOT, decision, POLICY, environment, number, now().strftime(incidents.TIME))
        except actions.Refused as refused:
            return report(number, f"No action. Asked for: **{wanted}**. Refused: {refused}.\n\n{why}",
                          handover=True, action="none")
        sha = actions.commit(ROOT, change)
        try:
            actions.git(ROOT, "push", "-q", "origin", "HEAD:main")
            break
        except Exception:  # somebody else pushed first; redo on the new main
            time.sleep(5)
    else:
        sys.exit("could not push the action")
    link = f"{env('GITHUB_SERVER_URL')}/{env('GITHUB_REPOSITORY')}/commit/{sha}"
    text = (f"Action in {environment}: **{change['summary']}**. Commit: {link}\n"
            f"The next run is at least {POLICY['settle_minutes']} minutes away.\n\n{why}")
    if decision["action"] == "rollback":
        source = actions.source_of(ROOT, decision["target"], change["from"])
        text += (f"\n\nThe change that was rolled back is still on main: the next build deploys it to staging "
                 f"again. Revert it (release built from {source[:12]}).")
    report(number, text, action=decision["action"], target=decision["target"], commit=sha)
    if decision["action"] == "rollback" and environment == "prod":
        # promote.yml takes the newest staging-verified status: make it refuse the bad release.
        verified = actions.git(ROOT, "log", "-1", "--format=%H", "--", *promote_gate.STAGING_FILES).strip()
        repo_api("POST", f"/statuses/{verified}", {
            "state": "failure", "context": "staging-verified",
            "description": f"prod was rolled back by the agent, issue #{number}"})


# ---------- database operations

def op_comment(number, kind, text):
    comment(number, f"{operations.MARKER}{kind} -->\n{text}")


def commit_operation(environment, content, message, refuse_if_running):
    """One commit on main that writes one operations file."""
    target = ROOT / operations.path(environment)
    for _ in range(5):
        actions.git(ROOT, "fetch", "-q", "origin", "main")
        actions.git(ROOT, "reset", "-q", "--hard", "origin/main")
        if refuse_if_running and operations.running(target.read_text()):
            raise operations.Refused(f"another database operation is running in {environment}")
        if target.read_text() == content:
            return
        target.write_text(content)
        actions.git(ROOT, "commit", "-q", "-m", message, "--", operations.path(environment))
        try:
            actions.git(ROOT, "push", "-q", "origin", "HEAD:main")
            return
        except Exception:  # somebody else pushed first; redo on the new main
            time.sleep(5)
    sys.exit("could not push the operations file")


def op_start():
    number, owner_id, moment = int(env("ISSUE")), int(env("OWNER_ID")), now()
    if env("AGENT_ENABLED") != "true":
        return note("AGENT_ENABLED is not 'true'")
    issue = fetch_issue(number)
    try:
        decision = operations.parse(base64.b64decode(env("OPERATION")).decode(errors="replace"), moment)
        up = [e for e, on in (("staging", staging.is_up()), ("prod", env("PROD_UP") == "true")) if on]
        operations.check(decision, issue, owner_id, env("CUTOFF"), up, env("RESTORE_ENVS").split())
        environment = decision["env"]
        if decision["source"] == "point-in-time":
            set_status(number, "Todo")
            return op_comment(number, "handover", (
                f"Point-in-time restore is not done automatically. To restore {environment} as of "
                f"{decision['time']}, follow docs/runbooks/backup.md."))
        ident, content = operations.render(decision, number, moment)
        commit_operation(environment, content,
                         f"agent({environment}): database {decision['operation']} (issue #{number})\n\n"
                         f"Operation: {ident}", refuse_if_running=True)
    except operations.Refused as refused:
        set_status(number, "Todo")
        return comment(number, f"<!-- rwp-agent:refused -->\nNo database operation: {refused}.")
    op_comment(number, "started", f"Database **{decision['operation']}** of {environment} started "
                                  f"(`{ident}`). A restore takes the API down while it runs.")
    output(id=ident, env=environment, type=decision["operation"], decision=b64(json.dumps(decision)),
           requested=int(moment.timestamp()))


def ready(host):
    """A request that reads the database answers again."""
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"https://{host}/api/tags", timeout=10) as response:
                if response.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(10)
    return False


def op_finish():
    number, environment, ident = int(env("ISSUE")), env("ENVIRONMENT"), env("OPERATION_ID")
    # First of all take the Job away again: the sync that removes it lets the application log in.
    commit_operation(environment, operations.EMPTY,
                     f"agent({environment}): end database operation (issue #{number})\n\nOperation: {ident}",
                     refuse_if_running=False)
    decision = json.loads(base64.b64decode(env("DECISION")))
    up = ready(env("HOST"))
    state = "The API reads the database again." if up else "**The API does not answer `/api/tags`.**"
    failed = not env("REPORT")
    if failed:
        text = (f"The {decision['operation']} (`{ident}`) did not report success in time. A restore is one "
                "transaction: the data is either the old one or the fully restored one. Safety dump "
                f"`pre-restore/{ident}.dump` {'exists' if env('SAFETY') == 'true' else 'does not exist'}. "
                "See the Job's log in Loki and check the row counts.")
    else:
        try:
            text = operations.describe(
                json.loads(base64.b64decode(env("REPORT"))), decision,
                datetime.datetime.fromtimestamp(int(env("REQUESTED")), datetime.timezone.utc))
        except (ValueError, operations.Refused) as error:
            failed, text = True, f"The operation's report could not be read: {error}."
    op_comment(number, "done", f"{text}\n\n{state}")
    if failed or not up:
        report(number, "The database operation needs a look.", handover=True, action="none")
    else:
        repo_api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})


# ---------- records

def make_record(number, alerts, outcome):
    return incidents.record(TEMPLATE.read_text(), load_issue(number), alerts, actions.history(ROOT), outcome, now())


def alerts_from_issue(issue):
    """For a handover: what the issue itself says about its alerts (no index access)."""
    out = []
    for text in incidents.texts(issue):
        fields = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
        for key in gate_filter.bundle_keys(text):
            out.append({"bundle": key, "alert": fields.get("alert", "unknown"),
                        "severity": fields.get("severity", "unknown"), "state": "firing",
                        "startsAt": fields.get("started", issue["created_at"]), "endsAt": ""})
    return out


def output_records(records):
    output(records=b64(json.dumps(records)) if records else "")


def finish():
    number = int(env("ISSUE"))
    ran = env("THINK_RESULT") == "success" and env("ACT_RESULT") == "success"
    if not ran:
        report(number, f"The agent run failed: {env('GITHUB_SERVER_URL')}/{env('GITHUB_REPOSITORY')}"
                       f"/actions/runs/{env('GITHUB_RUN_ID')}", handover=True, action="none")
    issue = load_issue(number)
    if "needs-human" in issue["labels"]:
        output_records(dict([make_record(number, alerts_from_issue(issue), "needs human")]))


# ---------- incidents

def busy(environment):
    """An agent run for the environment is queued, running, or ended a short while ago."""
    runs = repo_api("GET", "/actions/workflows/agent.yml/runs?per_page=50")["workflow_runs"]
    quiet = datetime.timedelta(minutes=POLICY["settle_minutes"])
    return any(r["display_title"].startswith(f"agent {environment} ") and r["conclusion"] != "skipped"
               and (r["status"] != "completed" or now() - incidents.parse_time(r["updated_at"]) < quiet)
               for r in runs)


def run_incidents():
    runbooks = f"{env('GITHUB_SERVER_URL')}/{env('GITHUB_REPOSITORY')}/blob/main/docs/runbooks/"
    alerts = []
    for line in pathlib.Path(env("INDEX_FILE")).read_text().splitlines():
        alert = incidents.valid_alert(json.loads(line), runbooks)
        if alert:
            alerts.append(alert)
        else:
            print("::warning::skipped a malformed index object")
    owner_id, records = int(env("OWNER_ID")), {}
    found = [i for i in pages("/issues?state=all&labels=incident&creator=github-actions%5Bbot%5D")
             if "pull_request" not in i]
    recent = now() - datetime.timedelta(days=8)
    issues = [rest_issue(i, pages(f"/issues/{i['number']}/comments")
                         if i["state"] == "open" or incidents.parse_time(i["updated_at"]) > recent else [])
              for i in found]
    for environment in env("UP").split():
        number, reopen, new = incidents.route(environment, alerts, issues, now(), POLICY["window_hours"])
        if not new:
            continue
        if number is None:
            created = repo_api("POST", "/issues", {
                "title": f"Incident ({environment}): {new[0]['alert']}", "body": incidents.alert_lines(new[0]),
                "labels": ["incident", f"env:{environment}"]})
            number, new = created["number"], new[1:]
            set_status(number, "Todo")
        elif reopen:
            repo_api("PATCH", f"/issues/{number}", {"state": "open"})
            set_status(number, "Todo")
        for alert in new:
            comment(number, f"{incidents.ALERT}\n{incidents.alert_lines(alert)}")
        issues = [i for i in issues if i["number"] != number] + [load_issue(number)]
    for issue in issues:
        environment = incidents.env_of(issue)
        if issue["state"] != "OPEN" or environment not in env("UP").split():
            continue
        if incidents.state(issue, alerts) == "resolved":
            number = issue["number"]
            taken = [a for a in actions.history(ROOT) if a["issue"] == number]
            outcome = ("resolved after handover" if "needs-human" in issue["labels"]
                       else "resolved by agent" if taken else "resolved without an agent action")
            comment(number, f"{incidents.RESOLVED}\nResolved: all alerts of this incident stopped. "
                            f"Outcome: {outcome}; {len(taken)} action(s) by the agent.")
            key, text = make_record(number, alerts, outcome)
            records[key] = text
            repo_api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})
        elif env("AGENT_ENABLED") == "true" and incidents.should_dispatch(
                issue, alerts, POLICY, now(), owner_id, busy(environment)):
            repo_api("POST", "/actions/workflows/agent.yml/dispatches",
                     {"ref": "main", "inputs": {"issue": str(issue["number"]), "environment": environment}})
            note(f"started the agent for issue #{issue['number']}")
    if env("AGENT_ENABLED") == "true":
        open_code_tasks(issues)
    output_records(records)


def open_code_tasks(incident_issues):
    """One coding task, and one run of it, for each incident with a rollback (handoff.py)."""
    fresh = [a for a in actions.history(ROOT)
             if a["action"] == "rollback" and time.time() - a["time"] < POLICY["window_hours"] * 3600]
    if not fresh:
        return
    tasks = [i["body"] or "" for i in
             pages("/issues?state=all&labels=code-task&creator=github-actions%5Bbot%5D")]
    have = {number for body in tasks for number in re.findall(r"^incident: (\d+)\r?$", body, re.M)}
    bodies = {i["number"]: i["body"] for i in incident_issues}
    for rollback in fresh:
        if str(rollback["issue"]) in have or rollback["issue"] not in bodies:
            continue
        try:
            body = handoff.render(handoff.from_rollback(ROOT, rollback, bodies[rollback["issue"]]), ROOT)
        except handoff.Refused as refused:
            print(f"::warning::no coding task for incident #{rollback['issue']}: {refused}")
            continue
        created = repo_api("POST", "/issues", {
            "title": f"Fix after rollback (incident #{rollback['issue']})", "body": body, "labels": ["code-task"]})
        repo_api("POST", "/actions/workflows/agent.yml/dispatches",
                 {"ref": "main", "inputs": {"issue": str(created["number"]), "environment": "code"}})
        have.add(str(rollback["issue"]))
        note(f"opened coding task #{created['number']}")


if __name__ == "__main__":
    commands = {"gate": gate, "act": act, "finish": finish, "incidents": run_incidents,
                "op-start": op_start, "op-finish": op_finish}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
