"""Who may start or steer the agent, and which text reaches the model. Pure functions: no
network, no model. The repository is public, so anybody can open an issue or comment.

People are compared by numeric id, never by login or author_association.

An issue is a dict: number, title, body, state ("OPEN"/"CLOSED"), created_at, author,
edited_at, editor, labels, comments [{author, body, created_at, edited_at, editor}],
labeled [{actor, label, at}], renamed [{actor, at}]. A person is {"id": int, "type": str}
or None. Times are UTC strings of the form 2026-01-02T03:04:05Z, so they compare as text.
"""
import re

BOT_ID = 41898282  # github-actions[bot]
AGENT_LABELS = ("agent:plan", "agent:build")
BUNDLE = re.compile(r"^bundles/(staging|prod)/[A-Za-z0-9_]{1,80}-[0-9a-f]{8,64}-\d{8}T\d{4}\.json$")
# The first line of every comment of ours that other code reads. Model text is never first.
MARKER = "<!-- rwp-"
REPORT = "<!-- rwp-agent:report "


def is_owner(person, owner_id):
    return bool(person) and person.get("id") == owner_id


def is_bot(person):
    return bool(person) and person.get("type") == "Bot" and person.get("id") == BOT_ID


def trusted(item, owner_id, cutoff):
    """Text written by the owner or our bot, not edited by anyone else, and old enough."""
    author = item.get("author")
    if not (is_owner(author, owner_id) or is_bot(author)):
        return False
    if item["created_at"] > cutoff:
        return False
    if item.get("edited_at") is None:
        return True
    editor = item.get("editor")
    # An edit after the trigger is a race: the owner did not approve that text.
    return item["edited_at"] <= cutoff and (is_owner(editor, owner_id) or (is_bot(author) and is_bot(editor)))


def bundle_keys(text):
    keys = []
    for line in (text or "").replace("\r", "").split("\n"):
        if line.startswith("bundle: ") and BUNDLE.match(line[8:]) and line[8:] not in keys:
            keys.append(line[8:])
    return keys


def incident_env(issue, owner_id, cutoff):
    """The environment of an issue that incidents.yml opened itself, or None."""
    if not is_bot(issue["author"]) or "incident" not in issue["labels"]:
        return None
    if not trusted(issue, owner_id, cutoff):
        return None
    keys = bundle_keys(issue["body"])
    return BUNDLE.match(keys[0])[1] if keys else None


def owner_labels(issue, owner_id):
    """The agent labels the issue has now and that the owner put there."""
    last = {}
    for event in sorted(issue.get("labeled", []), key=lambda e: e["at"]):
        last[event["label"]] = event["actor"]
    return [label for label in AGENT_LABELS if label in issue["labels"] and is_owner(last.get(label), owner_id)]


def code_task(issue):
    """A task the pipeline made from a rollback (handoff.py)."""
    return is_bot(issue["author"]) and "code-task" in issue["labels"]


def reads_evidence(mode):
    """Only runs that cannot write code see logs, bundles or on-call text. A "build" run
    gets none of it, and runs where no AWS role can read it (agent.yml)."""
    return mode in ("incident", "plan")


def qualify(issue, owner_id, event, sender_id, cutoff, label=None):
    """(mode, why). mode is "incident", "plan", "build", "refused" (tell the sender) or None."""
    incident = incident_env(issue, owner_id, cutoff) is not None
    if event == "workflow_dispatch":
        if incident and issue["state"] == "OPEN":
            return "incident", ""
        if code_task(issue) and issue["state"] == "OPEN":
            return "build", ""
        return None, "not an open incident or coding task opened by the bot"
    if sender_id != owner_id:
        return None, "not the owner"
    if event == "issues":
        if label not in AGENT_LABELS:
            return None, "not an agent label"
        if incident and label == "agent:build":
            return "refused", ("an incident is for the on-call agent, which writes no code; "
                               "for a code change open an issue of your own")
        if incident or (is_owner(issue["author"], owner_id) and trusted(issue, owner_id, cutoff)):
            return label.split(":")[1], ""
        return "refused", "only issues opened by the owner, or incidents, may be given to the agent"
    if event == "issue_comment":
        if issue["state"] != "OPEN":
            return None, "the issue is closed"
        labels = owner_labels(issue, owner_id)
        if incident:
            return "incident", ""
        if "agent:build" in labels and is_owner(issue["author"], owner_id):
            return "build", ""
        if labels and is_owner(issue["author"], owner_id) and trusted(issue, owner_id, cutoff):
            return "plan", ""
        return None, "not an issue the agent works on"
    return None, "unknown event"


def blocked(issue, owner_id):
    """True after a handover, until the owner comments."""
    if "needs-human" not in issue["labels"]:
        return False
    reports = [c["created_at"] for c in issue["comments"]
               if is_bot(c["author"]) and c["body"].startswith(REPORT)]
    last = max(reports, default="")
    return not any(is_owner(c["author"], owner_id) and c["created_at"] > last for c in issue["comments"])


def model_text(issue, owner_id, cutoff):
    """The only issue text the model sees."""
    parts = []
    renames = issue.get("renamed", [])
    if all((is_owner(r["actor"], owner_id) or is_bot(r["actor"])) and r["at"] <= cutoff for r in renames):
        if is_owner(issue["author"], owner_id) or is_bot(issue["author"]):
            parts.append(f"Title: {issue['title']}")
    if trusted(issue, owner_id, cutoff):
        parts.append(issue["body"] or "")
    for comment in issue["comments"]:
        if not trusted(comment, owner_id, cutoff):
            continue
        if is_owner(comment["author"], owner_id):
            parts.append(f"--- comment by the owner, {comment['created_at']}\n{comment['body']}")
        elif comment["body"].startswith(MARKER):
            parts.append(f"--- record by the pipeline, {comment['created_at']}\n{comment['body']}")
    return "\n\n".join(parts)[-60000:] + "\n"
