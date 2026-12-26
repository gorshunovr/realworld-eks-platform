#!/usr/bin/env python3
"""May staging go to prod? Used by staging-verify.yml and promote.yml.

    promote_gate.py rolled-out STATUS.json   has ArgoCD in staging really rolled out the
                                             commit in $COMMIT? exit 0 yes, 3 not yet
    promote_gate.py decide                   outputs decision=go|blocked|waits|nothing

The pure functions hold every rule; main() only gathers facts from git and GitHub.
"""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import actions  # noqa: E402
from gate_filter import BOT_ID  # noqa: E402

NOW_LABEL = "promote:now"
MERGED = re.compile(r"<!-- rwp-code:merged ([0-9a-f]{40}) -->")
RENOVATE_ID = 29139614  # the numeric id of renovate[bot], the Renovate GitHub App
ENV_FILES = tuple(actions.envs_file(app, "staging") for app in actions.APPS)
VERSIONS = "gitops/platform/versions/{}.yaml"
STAGING_FILES = (*ENV_FILES, VERSIONS.format("staging"))
# What build.yml builds from; keep in step with its "paths".
BUILD_PATHS = (":(glob)*.go", "go.mod", "go.sum", "articles", "cache", "common", "users", "Dockerfile",
               ".dockerignore", "frontend", ".github/workflows/build.yml")
SHA = re.compile(r"[0-9a-f]{40}")


def parse_time(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def chart_versions(text):
    return dict(re.findall(r"^  ([a-z0-9-]+): \{.*version: ([^},\s]+)\}\s*$", text, re.M))


def rolled_out(report, env, versions, contains, now):
    """None once ArgoCD has applied this commit and everything is healthy, else why not.
    report: what the alert bridge writes; versions: the chart versions of the commit;
    contains(revision): does that git revision contain the commit."""
    try:
        age = (now - parse_time(report["time"])).total_seconds()
        apps = report["apps"]
        if report["env"] != env or not -60 <= age <= 180:
            return "the report is old or of another environment"
        missing = sorted({f"rwp-{env}", "api", "frontend", *versions} - set(apps))
        if missing:
            return f"no report of {', '.join(missing)}"
        for name, app in sorted(apps.items()):
            if app["sync"] != "Synced" or app["health"] != "Healthy" or app["phase"] == "Running":
                return f"{name} is {app['sync']}, {app['health']}"
            revision = str(app["revision"])
            if name in versions:
                if revision != versions[name]:
                    return f"{name} still runs {revision}"
            elif not SHA.fullmatch(revision) or not contains(revision):
                return f"{name} has not reached the commit"
    except (KeyError, TypeError, AttributeError, ValueError):
        return "the report has an unexpected shape"
    return None


def incident_block(issues, verified_at):
    """("blocked"|"waits", why) or None. issues: incident issues as the REST API returns them (bot-created)."""
    for issue in issues:
        labels = [label["name"] for label in issue["labels"]]
        if issue["state"] == "open":
            return "blocked", f"incident #{issue['number']} is open"
        if "env:staging" in labels and max(issue["created_at"], issue["closed_at"] or "") >= verified_at:
            return "waits", f"staging had incident #{issue['number']} after it was verified"
    return None


def decide(facts, now):
    """("go"|"blocked"|"waits"|"nothing", why). blocked: may go by itself later; waits: only a
    person or a new version changes it (waiting.py tells the owner). facts: verified ({state, login, at} or None), differs,
    manual, soak_minutes, issues, rollback (why it blocks, or None), auto_promote,
    dependencies_only, forced (the issues whose waiting change the owner labelled promote:now)."""
    if not facts["differs"]:
        return "nothing", "prod already has what staging has"
    verified = facts["verified"]
    if not verified:
        return "blocked", "staging has no staging-verified status yet"
    if verified["state"] != "success" or verified["login"] != "github-actions[bot]":
        return "waits", "staging has no successful staging-verified status"
    if facts["manual"]:  # the owner's click: verification is still required
        return "go", "promoted by hand"
    if facts["forced"]:
        # Without the soak, and an open incident in prod doesn't stop its own fix. Trouble in
        # staging still does: it puts the tests in doubt.
        staging = [i for i in facts["issues"] if "env:staging" in [label["name"] for label in i["labels"]]]
        stop = incident_block(staging, verified["at"]) or (facts["rollback"] and ("waits", facts["rollback"]))
        asked = ", ".join(f"#{n}" for n in facts["forced"])
        return stop or ("go", f"verified; the owner asked in {asked} not to wait")
    if not (facts["auto_promote"] or facts["dependencies_only"]):
        return "waits", "not only dependency updates, and AUTO_PROMOTE is off"
    if now - parse_time(verified["at"]) < datetime.timedelta(minutes=facts["soak_minutes"]):
        return "blocked", f"soaking for {facts['soak_minutes']} minutes"
    return (incident_block(facts["issues"], verified["at"]) or (facts["rollback"] and ("waits", facts["rollback"]))
            or ("go", "verified, soaked, no incident"))


def asked_at(events, owner_id):
    """When the owner put promote:now on an issue, or None if the newest one is somebody else's."""
    labels = [e for e in events if e["event"] == "labeled" and e["label"]["name"] == NOW_LABEL]
    last = max(labels, key=lambda e: e["created_at"], default=None)
    return last["created_at"] if last and (last["actor"] or {}).get("id") == owner_id else None


def merged_change(number, comments_of, tasks):
    """The newest merged change of an issue: its own, or for an incident that of its coding task."""
    comments = list(comments_of(number))
    for task in tasks:
        if re.search(rf"^incident: {number}\r?$", task["body"] or "", re.M):
            comments += task["comments"]
    found = [(c["created_at"], m[1]) for c in comments
             if c["user"]["id"] == BOT_ID and (m := MERGED.match(c["body"]))]
    return max(found)[1] if found else None


def renovate_only(commits, pulls_of):
    """Is every one of these commits the merge of a pull request by the Renovate app?"""
    return bool(commits) and all(
        any(p.get("merged_at") and p.get("merge_commit_sha") == commit and (p.get("user") or {}).get("id") == RENOVATE_ID
            for p in pulls_of(commit)) for commit in commits)


# ---------- git

def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def is_ancestor(repo, old, new):
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", old, new],
                          capture_output=True).returncode == 0


def read(repo, path):
    return pathlib.Path(repo, path).read_text()


def digest(repo, app, env):
    return actions.read_env(read(repo, actions.envs_file(app, env))).get("image.digest", "")


def staging_source(repo):
    return git(repo, "log", "-1", "--format=%(trailers:key=Source,valueonly)", "--", *ENV_FILES).split("\n")[0]


def differs(repo):
    """(the images differ, the chart versions differ) between staging and prod."""
    images = any(digest(repo, a, "staging") != digest(repo, a, "prod") for a in actions.APPS)
    charts = chart_versions(read(repo, VERSIONS.format("staging"))) != chart_versions(read(repo, VERSIONS.format("prod")))
    return images, charts


def changes(repo):
    """The commits that promoting would bring to prod, or None if that cannot be told."""
    images, charts = differs(repo)
    commits = []
    if images:
        new = staging_source(repo)
        for app in actions.APPS:
            try:
                old = actions.source_of(repo, app, digest(repo, app, "prod"))
            except actions.Refused:
                return None
            if not SHA.fullmatch(new):
                return None
            found = git(repo, "log", "--first-parent", "--format=%H", f"{old}..{new}", "--", *BUILD_PATHS).split()
            if not found and digest(repo, app, "staging") != digest(repo, app, "prod"):
                return None
            commits += found
    if charts:
        path, prod = VERSIONS.format("staging"), chart_versions(read(repo, VERSIONS.format("prod")))
        for commit in git(repo, "log", "--first-parent", "--format=%H", "--", path).split():
            if chart_versions(git(repo, "show", f"{commit}:{path}")) == prod:
                commits += git(repo, "log", "--first-parent", "--format=%H", f"{commit}..HEAD", "--", path).split()
                break
        else:
            return None
    return sorted(set(commits))


def promoted_since(repo, commit, agents):
    """Has a person changed a prod digest since this commit?"""
    for app in actions.APPS:
        seen = actions.versions(repo, actions.envs_file(app, "prod"))
        for (changed, found), (_, before) in zip(seen, seen[1:]):
            if found != before and changed not in agents and is_ancestor(repo, commit, changed):
                return True
    return False


def rollback_block(repo, fixed=lambda rollback: False):
    """A rollback by the agent blocks automatic promotion until
      (a) a person has promoted since (a prod digest change that is not the agent's), or
      (b) fixed(rollback): its incident is closed and the merged fix of its coding task is
          part of the code staging's images were built from."""
    done = actions.history(repo)
    agents = {a["commit"] for a in done}
    for rollback in reversed([a for a in done if a["action"] == "rollback"]):
        if promoted_since(repo, rollback["commit"], agents):
            return None  # this also covers everything older
        if not fixed(rollback):
            return (f"the agent rolled back {rollback['target']} in {rollback['env']} "
                    f"(issue #{rollback['issue']}); promote by hand once to allow it again")
    return None


def fix_is_in(incident, tasks, source, contains):
    """incident and tasks: REST issues, tasks with their "comments". True if the incident is
    closed and a fix that was merged for it is contained in source."""
    if incident["state"] != "closed":
        return False
    for task in tasks:
        if not re.search(rf"^incident: {incident['number']}\r?$", task["body"] or "", re.M):
            continue
        for comment in task["comments"]:
            merged = MERGED.match(comment["body"])
            if merged and comment["user"]["id"] == BOT_ID and contains(merged[1], source):
                return True
    return False


# ---------- I/O

def main_rolled_out(path):
    env = os.environ
    repo, commit = ".", env["COMMIT"]

    def contains(revision):
        return is_ancestor(repo, commit, revision)

    git(repo, "fetch", "-q", "origin", "main")
    reason = rolled_out(json.loads(pathlib.Path(path).read_text()), "staging",
                        chart_versions(git(repo, "show", f"{commit}:{VERSIONS.format('staging')}")),
                        contains, datetime.datetime.now(datetime.timezone.utc))
    print(reason or "rolled out and healthy")
    sys.exit(3 if reason else 0)


def main_decide():
    from agent_cli import output, pages, repo_api
    env = os.environ.get
    repo = "."
    commit = git(repo, "log", "-1", "--format=%H", "--", *STAGING_FILES).strip()
    statuses = repo_api("GET", f"/commits/{commit}/statuses?per_page=100")  # newest first
    latest = next((s for s in statuses if s["context"] == "staging-verified"), None)
    manual = env("AUTOMATIC") != "true"
    facts = {
        "differs": any(differs(repo)), "manual": manual,
        "verified": latest and {"state": latest["state"], "login": latest["creator"]["login"],
                                "at": latest["created_at"]},
        "soak_minutes": int(env("SOAK_MINUTES") or 60), "auto_promote": env("AUTO_PROMOTE") == "true",
        "issues": [], "rollback": None, "dependencies_only": False, "forced": [],
    }
    if facts["differs"] and not manual:
        found = pages("/issues?state=all&labels=incident&creator=github-actions%5Bbot%5D")
        facts["issues"] = [i for i in found if "pull_request" not in i]
        tasks = []
        for task in pages("/issues?state=all&labels=code-task&creator=github-actions%5Bbot%5D"):
            tasks.append({**task, "comments": pages(f"/issues/{task['number']}/comments")})
        source = staging_source(repo)

        def fixed(rollback):
            incident = next((i for i in facts["issues"] if i["number"] == rollback["issue"]), None)
            return bool(incident and SHA.fullmatch(source)) and fix_is_in(
                incident, tasks, source, lambda old, new: is_ancestor(repo, old, new))

        facts["rollback"] = rollback_block(repo, fixed)
        commits = changes(repo)
        facts["dependencies_only"] = commits is not None and renovate_only(
            commits, lambda sha: repo_api("GET", f"/commits/{sha}/pulls"))
        rolled_back = max((a["time"] for a in actions.history(repo) if a["action"] == "rollback"), default=0)
        for issue in pages(f"/issues?state=all&labels={NOW_LABEL.replace(':', '%3A')}"):
            number = issue["number"]
            asked = asked_at(pages(f"/issues/{number}/events"), int(env("OWNER_ID")))
            # Only while its change waits for prod, so an old label promotes nothing.
            if asked and merged_change(number, lambda n: pages(f"/issues/{n}/comments"), tasks) in (commits or []):
                facts["forced"].append(number)
                if parse_time(asked).timestamp() > rolled_back:
                    facts["rollback"] = None  # the person who may lift that block just did
    decision, why = decide(facts, datetime.datetime.now(datetime.timezone.utc))
    print(f"::notice::{decision}: {why}")
    output(decision=decision, commit=commit, why=why, verified=latest["created_at"] if latest else "-",
           forced=" ".join(map(str, facts["forced"])))


if __name__ == "__main__":
    if sys.argv[1:2] == ["rolled-out"] and len(sys.argv) == 3:
        main_rolled_out(sys.argv[2])
    elif sys.argv[1:] == ["decide"]:
        main_decide()
    else:
        sys.exit(__doc__)
