"""The three things the agent may do alone: roll back a release, restart, add api pods.

The model only names one of them. Everything here is deterministic: it checks the request,
works out the new value from git, and refuses what was already tried in this incident.
An action is one commit on main that changes one key of one envs file; its trailers are the
history of the incident.
"""
import json
import re
import subprocess

APPS = ("api", "frontend")
ZERO = "sha256:" + "0" * 64
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
KEYS = {"rollback": "image.digest", "restart": "restartedAt", "scale": "autoscaling.min"}


class Refused(Exception):
    """The action is not done; the text is shown in the issue."""


def envs_file(app, env):
    return f"gitops/apps/{app}/envs/{env}.yaml"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


# ---------- the model's answer

def parse_decision(text):
    """Strict JSON with exactly four keys. The reason is free text and stays untrusted."""
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\n(.*)\n```", text, re.S)
    try:
        d = json.loads(fenced[1] if fenced else text)
    except (ValueError, RecursionError):
        raise Refused("the answer is not JSON") from None
    if not isinstance(d, dict) or set(d) != {"action", "target", "value", "reason"}:
        raise Refused("the answer must have exactly the keys action, target, value, reason")
    action, target, value = d["action"], d["target"], d["value"]
    if action not in ("rollback", "restart", "scale", "none"):
        raise Refused("unknown action")
    if not isinstance(d["reason"], str) or len(d["reason"]) > 2000:
        raise Refused("the reason must be a short text")
    if action == "none":
        if target is not None or value is not None:
            raise Refused("none takes no target and no value")
    elif target not in APPS:
        raise Refused("unknown target")
    elif action == "scale":
        if type(value) is not int:
            raise Refused("scale needs a whole number")
    elif value is not None:
        raise Refused(f"{action} takes no value")
    return d


# ---------- envs files: a few nested keys and comments, edited as text so comments stay

def read_env(text):
    """{"image.digest": ..., ...}. Refuses anything but `key:` and `  key: value` lines."""
    values, section = {}, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"( {2})?([A-Za-z]+):(?: +([^#{}\[\]&*|>]+?))?(?: +#.*)?", line)
        if not match or (match[1] and section is None):
            raise Refused("the envs file has a shape this script does not edit")
        indent, key, value = match.groups()
        name = f"{section}.{key}" if indent else key
        if not indent:
            section = key if value is None else None
        if value is not None:
            if name in values:
                raise Refused("the envs file has a key twice")
            values[name] = value.strip('"')
    return values


def set_value(text, key, value):
    """The text with one key set, and nothing else changed."""
    before = read_env(text)
    parent, _, child = key.rpartition(".")
    line = f"{'  ' if parent else ''}{child}: {value}"
    lines, section, done = text.splitlines(), None, False
    for number, old in enumerate(lines):
        top = re.match(r"([A-Za-z]+):", old)
        if top:
            section = top[1]
        here = re.match(r"( {2})?([A-Za-z]+):", old)
        if here and here[2] == child and bool(here[1]) == bool(parent) and (not parent or section == parent):
            lines[number], done = line, True
    if not done:
        if parent and parent + ":" in (x.rstrip() for x in lines):
            lines.insert([x.rstrip() for x in lines].index(parent + ":") + 1, line)
        else:
            lines += [f"{parent}:", line] if parent else [line]
    new = "\n".join(lines) + "\n"
    after = read_env(new)
    if {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} != {key}:
        raise Refused("the edit would change more than one key")
    return new


# ---------- git history

def versions(repo, path, ref="HEAD"):
    """[(commit, digest)] of an envs file on main, newest first."""
    out = []
    for commit in git(repo, "log", "--first-parent", "--format=%H", ref, "--", path).split():
        try:
            digest = read_env(git(repo, "show", f"{commit}:{path}")).get("image.digest", "")
        except (subprocess.CalledProcessError, Refused):
            continue
        out.append((commit, digest))
    return out


def trailers(message):
    block = message.strip().split("\n\n")[-1]
    return dict(re.findall(r"^([A-Za-z-]+): (.*)$", block, re.M))


def history(repo, ref="HEAD"):
    """Every action of the agent on main, oldest first."""
    log = git(repo, "log", "--first-parent", "--reverse", "--grep=^Agent-Issue: ", "--format=%H%x00%ct%x00%B%x01", ref)
    out = []
    for record in log.split("\x01"):
        if not record.strip():
            continue
        commit, when, message = record.strip("\n").split("\x00", 2)
        t = trailers(message)
        if {"Agent-Issue", "Agent-Env", "Agent-Action", "Agent-Target", "Agent-Value"} <= t.keys():
            out.append({"commit": commit, "time": int(when), "issue": int(t["Agent-Issue"]), "env": t["Agent-Env"],
                        "action": t["Agent-Action"], "target": t["Agent-Target"], "value": t["Agent-Value"],
                        "from": t.get("Agent-From", "")})
    return out


def settling(done, env, now, minutes):
    """Seconds still to wait after the last action in this environment."""
    last = max((a["time"] for a in done if a["env"] == env), default=0)
    return max(0, last + minutes * 60 - now)


def source_of(repo, app, digest, ref="HEAD"):
    """The source commit of an image: the Source trailer of the build.yml commit that
    wrote the digest to staging (prod digests are copies of staging ones)."""
    path = envs_file(app, "staging")
    for commit, found in reversed(versions(repo, path, ref)):
        if found == digest:
            source = git(repo, "log", "-1", "--format=%(trailers:key=Source,valueonly)", commit).split("\n")[0]
            if re.fullmatch(r"[0-9a-f]{40}", source):
                return source
    raise Refused(f"no recorded source commit for {app} image {digest[:19]}")


def schema(repo, source):
    """Everything that decides what `api migrate` does to the database, at one commit."""
    try:
        names = git(repo, "ls-tree", "-r", "--name-only", source).split("\n")
        parts = [git(repo, "show", f"{source}:migrate.go")]
        for name in sorted(names):
            if name == "common/nullable.go":
                parts.append(git(repo, "show", f"{source}:{name}"))
            elif name.endswith("models.go") and not name.startswith("frontend/"):
                text = git(repo, "show", f"{source}:{name}")
                if re.search(r"^type \($", text, re.M):
                    parts.append(text)
                else:  # struct and table name declarations; query code may differ
                    parts += re.findall(r"^type \w+ struct \{.*?^\}$|^func \([^)]*\) TableName\(.*?^\}$",
                                        text, re.M | re.S)
        parts += re.findall(r"^\s*(?:require )?(gorm\.io/\S+ \S+)", git(repo, "show", f"{source}:go.mod"), re.M)
    except subprocess.CalledProcessError:
        raise Refused(f"cannot read the database code of commit {source[:12]}") from None
    return "\n".join(parts)


def previous_digest(seen, tried):
    """The newest image that ran before the current one first appeared and that this
    incident has not already deployed or left. seen is versions(), newest first."""
    if not seen:
        return None
    current = seen[0][1]
    first = max(i for i, (_, digest) in enumerate(seen) if digest == current)
    for _, digest in seen[first + 1:]:
        if digest != current and digest != ZERO and DIGEST.match(digest) and digest not in tried:
            return digest
    return None


# ---------- one action

def plan(repo, decision, policy, env, issue, stamp):
    """What to commit for this decision: {path, text, message, summary}. Raises Refused."""
    action, app, value = decision["action"], decision["target"], decision["value"]
    if env not in policy["environments"]:
        raise Refused(f"the policy does not cover {env}")
    if action == "none":
        raise Refused("the model chose to do nothing")
    if app not in policy["actions"].get(action, []):
        raise Refused(f"the policy does not allow {action} of {app}")
    path = envs_file(app, env)
    with open(f"{repo}/{path}") as handle:
        text = handle.read()
    values = read_env(text)
    current = values.get("image.digest", "")
    done = [a for a in history(repo) if a["issue"] == issue and a["env"] == env and a["target"] == app]
    extra, origin = [], ""

    if action == "rollback":
        tried = {d for a in done if a["action"] == "rollback" for d in (a["value"], a["from"])}
        digest = previous_digest(versions(repo, path), tried)
        if not digest:
            raise Refused(f"no earlier {app} release is left to roll back to")
        bad, good = source_of(repo, app, current), source_of(repo, app, digest)
        if app == "api" and schema(repo, bad) != schema(repo, good):
            raise Refused(f"the database code differs between {good[:12]} and {bad[:12]}; "
                          "a person must decide whether the older version works with this schema")
        new, key_value, identity, origin = digest, digest, digest, current
        summary = f"roll back {app} from the build of {bad[:12]} to the build of {good[:12]}"
        extra = [f"Agent-From: {current}"]
    elif action == "restart":
        identity = current
        if any(a["action"] == "restart" and a["value"] == identity for a in done):
            raise Refused(f"{app} was already restarted on this release in this incident")
        new = key_value = f'"{stamp}"'
        summary = f"restart {app}"
    else:
        ceiling = policy["api_min_replicas_ceiling"]
        with open(f"{repo}/gitops/apps/{app}/values.yaml") as handle:
            chart = re.search(r"^autoscaling: \{min: (\d+), max: (\d+)", handle.read(), re.M)
        if not chart:
            raise Refused("cannot read the autoscaling limits of the chart")
        lowest = int(values.get("autoscaling.min", chart[1]))
        ceiling = min(ceiling, int(chart[2]))
        if not lowest < value <= ceiling:
            raise Refused(f"the minimum is {lowest} and may only be raised, up to {ceiling}")
        new = key_value = identity = str(value)
        summary = f"raise the minimum of {app} pods from {lowest} to {value}"

    # The loop stop: never the same action with the same result twice in one incident.
    if any(a["action"] == action and a["value"] == identity for a in done):
        raise Refused("this exact action was already done in this incident")

    lines = [f"Agent-Issue: {issue}", f"Agent-Env: {env}", f"Agent-Action: {action}",
             f"Agent-Target: {app}", f"Agent-Value: {identity}", *extra]
    # A restart or scale keeps the release, so it keeps the release's Source trailer and
    # staging-verify checks it again. A rollback gets none: it is never promotable.
    if env == "staging" and action != "rollback":
        source = git(repo, "log", "-1", "--format=%(trailers:key=Source,valueonly)", "--",
                     *(envs_file(a, "staging") for a in APPS)).split("\n")[0]
        if source:
            lines.append(f"Source: {source}")
    return {"path": path, "text": set_value(text, KEYS[action], new), "summary": summary,
            "message": f"agent({env}): {action} {app} (issue #{issue})\n\n" + "\n".join(lines) + "\n",
            "key": KEYS[action], "value": key_value, "from": origin}


def commit(repo, change):
    """Writes the change and commits it, after checking that it is that one file and key."""
    with open(f"{repo}/{change['path']}") as handle:
        old = read_env(handle.read())
    with open(f"{repo}/{change['path']}", "w") as handle:
        handle.write(change["text"])
    new = read_env(change["text"])
    changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
    touched = git(repo, "status", "--porcelain", "--untracked-files=all").split("\n")
    if changed != {change["key"]} or [line[3:] for line in touched if line] != [change["path"]]:
        raise RuntimeError("the change touches more than one file or key")
    git(repo, "commit", "-q", "-m", change["message"], "--", change["path"])
    return git(repo, "rev-parse", "HEAD").strip()
