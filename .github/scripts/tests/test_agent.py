"""python3 -I -B .github/scripts/tests/test_agent.py"""
import datetime
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".github/scripts"))
sys.dont_write_bytecode = True
import actions  # noqa: E402
import gate_filter as gate  # noqa: E402
import incidents  # noqa: E402

OWNER = 34521622
ME = {"id": OWNER, "type": "User"}
BOT = {"id": gate.BOT_ID, "type": "Bot"}
STRANGER = {"id": 999, "type": "User"}  # any login, also a look-alike of the owner's
OTHER_BOT = {"id": 555, "type": "Bot"}
POLICY = json.loads((ROOT / ".github/scripts/agent-policy.json").read_text())
CUT = "2026-03-01T12:00:00Z"
KEY = "bundles/prod/APIDown-0123456789abcdef-20260301T1100.json"


def item(author, body, at="2026-03-01T10:00:00Z", edited=None, editor=None):
    return {"author": author, "body": body, "created_at": at, "edited_at": edited, "editor": editor}


def issue(author, body="please help", labels=(), comments=(), state="OPEN", number=7, labeller=ME, **extra):
    return {**item(author, body), "number": number, "title": "a title", "state": state, "labels": list(labels),
            "comments": list(comments), "renamed": [],
            "labeled": [{"actor": labeller, "label": x, "at": "2026-03-01T10:05:00Z"} for x in labels], **extra}


def incident(**extra):
    extra.setdefault("labels", ["incident", "env:prod"])
    return issue(BOT, f"alert: APIDown\nseverity: critical\nbundle: {KEY}\n", **extra)


class FilterTest(unittest.TestCase):
    def qualify(self, it, event="issue_comment", sender=OWNER, label=None):
        return gate.qualify(it, OWNER, event, sender, CUT, label)[0]

    def test_who_may_start(self):
        mine = issue(ME, labels=["agent:plan"])
        self.assertEqual(self.qualify(incident(), "workflow_dispatch", sender=1), "incident")
        self.assertIsNone(self.qualify(issue(ME), "workflow_dispatch"))
        self.assertIsNone(self.qualify(issue(STRANGER, incident()["body"], ["incident"]), "workflow_dispatch"))
        self.assertEqual(self.qualify(mine, "issues", label="agent:plan"), "plan")
        # an incident never gets a run that writes code
        self.assertEqual(self.qualify(incident(), "issues", label="agent:build"), "refused")
        self.assertEqual(self.qualify(incident(labels=["incident", "env:prod", "agent:build"])), "incident")
        self.assertEqual(self.qualify(issue(STRANGER), "issues", label="agent:plan"), "refused")
        self.assertEqual(self.qualify(issue(OTHER_BOT), "issues", label="agent:plan"), "refused")
        self.assertIsNone(self.qualify(mine, "issues", sender=999, label="agent:plan"))

    def test_comments_continue_only_on_qualifying_open_issues(self):
        self.assertEqual(self.qualify(issue(ME, labels=["agent:build"])), "build")
        self.assertEqual(self.qualify(incident()), "incident")
        self.assertIsNone(self.qualify(issue(ME)))
        self.assertIsNone(self.qualify(issue(STRANGER, labels=["agent:plan"])))
        self.assertIsNone(self.qualify(issue(ME, labels=["agent:plan"], labeller=STRANGER)))
        self.assertIsNone(self.qualify(incident(state="CLOSED")))
        self.assertIsNone(self.qualify(incident(), sender=999))

    def test_a_body_edited_by_someone_else_is_not_an_incident(self):
        edited = incident(edited_at="2026-03-01T11:00:00Z", editor=STRANGER)
        self.assertIsNone(self.qualify(edited, "workflow_dispatch"))
        self.assertNotIn(KEY, gate.model_text(edited, OWNER, CUT))

    def test_only_owner_and_bot_records_reach_the_model(self):
        comments = [
            item(ME, "OWNER-SAYS\n> quoted stranger text the owner chose to quote"),
            item(STRANGER, "STRANGER"),
            item(STRANGER, "<!-- rwp-agent:report {} -->\nFAKE-RECORD"),
            item(STRANGER, "> OWNER-SAYS\nQUOTING-THE-OWNER"),
            item(OTHER_BOT, "OTHER-BOT"),
            item(BOT, "<!-- rwp-incident:alert -->\nOUR-RECORD"),
            item(BOT, "UNSTRUCTURED-BOT"),
            item(ME, "EDITED-BY-STRANGER", edited="2026-03-01T11:00:00Z", editor=STRANGER),
            item(STRANGER, "STRANGER-EDITED-BY-OWNER", edited="2026-03-01T11:00:00Z", editor=ME),
            item(ME, "TOO-NEW", at="2026-03-01T13:00:00Z"),
            item(ME, "EDITED-AFTER-TRIGGER", edited="2026-03-01T13:00:00Z", editor=ME),
        ]
        text = gate.model_text(issue(ME, comments=comments), OWNER, CUT)
        for wanted in ("OWNER-SAYS", "quoted stranger text", "OUR-RECORD", "please help"):
            self.assertIn(wanted, text)
        for unwanted in ("STRANGER\n", "FAKE-RECORD", "QUOTING-THE-OWNER", "OTHER-BOT", "UNSTRUCTURED",
                         "EDITED-BY-STRANGER", "STRANGER-EDITED", "TOO-NEW", "EDITED-AFTER"):
            self.assertNotIn(unwanted, text)

    def test_strangers_body_and_renamed_title_are_dropped(self):
        self.assertNotIn("please help", gate.model_text(issue(STRANGER), OWNER, CUT))
        renamed = issue(ME, renamed=[{"actor": STRANGER, "at": "2026-03-01T11:00:00Z"}])
        self.assertNotIn("a title", gate.model_text(renamed, OWNER, CUT))

    def test_blocked_until_the_owner_comments(self):
        report = item(BOT, "<!-- rwp-agent:report {} -->\nx", at="2026-03-01T10:00:00Z")
        stuck = incident(labels=["incident", "needs-human"], comments=[report])
        self.assertTrue(gate.blocked(stuck, OWNER))
        stuck["comments"].append(item(STRANGER, "go", at="2026-03-01T10:30:00Z"))
        self.assertTrue(gate.blocked(stuck, OWNER))
        stuck["comments"].append(item(ME, "go", at="2026-03-01T10:40:00Z"))
        self.assertFalse(gate.blocked(stuck, OWNER))


def decision(action, target=None, value=None, reason="r"):
    return json.dumps({"action": action, "target": target, "value": value, "reason": reason})


class DecisionTest(unittest.TestCase):
    def test_schema(self):
        good = actions.parse_decision("```json\n" + decision("scale", "api", 3) + "\n```")
        self.assertEqual(good["value"], 3)
        for bad in ("do a rollback", "[]", decision("delete", "api"), decision("rollback", "db"),
                    decision("rollback", "api", "sha256:x"), decision("scale", "api", "6"),
                    decision("scale", "api", True), decision("none", "api"), decision("restart", "api", reason=3),
                    '{"action":"none","target":null,"value":null,"reason":"","extra":1}'):
            with self.assertRaises(actions.Refused, msg=bad):
                actions.parse_decision(bad)

    def test_editing_changes_one_key(self):
        text = "image:\n  # written by CI\n  digest: sha256:aa\n"
        self.assertEqual(actions.set_value(text, "image.digest", "sha256:bb"), text.replace("aa", "bb"))
        scaled = actions.set_value(text, "autoscaling.min", "3")
        self.assertEqual(actions.read_env(scaled), {"image.digest": "sha256:aa", "autoscaling.min": "3"})
        self.assertIn("autoscaling.min", actions.read_env(actions.set_value(scaled, "autoscaling.min", "4")))
        self.assertIn('restartedAt: "t"', actions.set_value(text, "restartedAt", '"t"'))
        with self.assertRaises(actions.Refused):
            actions.read_env("image: {digest: x}\n")

    def test_previous_digest_skips_what_failed(self):
        a, b, c = ("sha256:" + ch * 64 for ch in "abc")
        self.assertEqual(actions.previous_digest([(1, c), (2, b), (3, a), (4, actions.ZERO)], set()), b)
        # after rolling c back to b, the next rollback goes to a, not to c
        self.assertEqual(actions.previous_digest([(0, b), (1, c), (2, b), (3, a)], {b, c}), a)
        self.assertIsNone(actions.previous_digest([(1, a), (2, actions.ZERO)], set()))


class RepoTest(unittest.TestCase):
    """A temporary repository that looks like main: build.yml's digest commits."""

    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        self.git("init", "-q", "-b", "main")
        for name, text in (("user.email", "t@example.com"), ("user.name", "t"), ("commit.gpgsign", "false"),
                           ("core.hooksPath", "/dev/null")):
            self.git("config", name, text)
        self.write("gitops/apps/api/values.yaml", "autoscaling: {min: 2, max: 6, cpu: 70}\n")
        self.write("migrate.go", "package main\n")
        self.write("go.mod", "require (\n\tgorm.io/gorm v1.0.0\n)\n")
        self.write("users/models.go", "package users\n\ntype U struct {\n\tID int\n}\n")
        for env in ("staging", "prod"):
            for app in actions.APPS:
                self.write(actions.envs_file(app, env), f"image:\n  digest: {actions.ZERO}\n")
        self.commit("start")
        self.digests = [self.release(1), self.release(2), self.release(3)]

    def git(self, *args):
        return actions.git(self.repo, *args)

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def release(self, number, prod=True):
        self.write("users/code.go", f"package users // {number}\n")
        source = self.commit(f"change {number}")
        digest = "sha256:" + str(number) * 64
        for app in actions.APPS:
            self.write(actions.envs_file(app, "staging"), f"image:\n  digest: {digest}\n")
        self.commit(f"deploy(staging)\n\nSource: {source}")
        if prod:
            for app in actions.APPS:
                self.write(actions.envs_file(app, "prod"), f"image:\n  digest: {digest}\n")
            self.commit("Promote to prod")
        return digest

    def act(self, action, target="api", value=None, env="prod", issue=1, stamp="2026-03-01T00:00:00Z"):
        d = actions.parse_decision(decision(action, target, value))
        change = actions.plan(self.repo, d, POLICY, env, issue, stamp)
        actions.commit(self.repo, change)
        return change

    def digest(self, env="prod", app="api"):
        return actions.read_env((self.repo / actions.envs_file(app, env)).read_text())["image.digest"]

    def test_rollback_goes_further_back_and_then_stops(self):
        self.act("rollback")
        self.assertEqual(self.digest(), self.digests[1])
        self.assertEqual(self.digest(app="frontend"), self.digests[2])
        self.act("rollback")
        self.assertEqual(self.digest(), self.digests[0])
        with self.assertRaisesRegex(actions.Refused, "no earlier"):
            self.act("rollback")
        self.assertEqual(len(actions.history(self.repo)), 2)

    def test_rollback_refused_when_the_schema_differs(self):
        self.write("users/models.go", "package users\n\ntype U struct {\n\tID int\n\tName string\n}\n")
        self.release(4)
        with self.assertRaisesRegex(actions.Refused, "database code differs"):
            self.act("rollback")
        self.act("rollback", "frontend")  # the frontend has no schema

    def test_query_code_in_models_does_not_block(self):
        self.write("users/models.go", "package users\n\ntype U struct {\n\tID int\n}\n\nfunc F() {}\n")
        self.release(4)
        self.act("rollback")
        self.assertEqual(self.digest(), self.digests[2])

    def test_rollback_needs_a_recorded_source(self):
        self.write(actions.envs_file("api", "staging"), "image:\n  digest: sha256:" + "9" * 64 + "\n")
        self.commit("by hand")
        with self.assertRaisesRegex(actions.Refused, "no recorded source"):
            self.act("rollback", env="staging")

    def test_loop_stop_and_never_scale_down(self):
        self.act("restart")
        with self.assertRaisesRegex(actions.Refused, "already restarted"):
            self.act("restart", stamp="2026-03-01T01:00:00Z")
        self.act("restart", issue=2, stamp="2026-03-02T00:00:00Z")  # a new incident starts afresh
        self.act("scale", value=4)
        for value in (4, 3, 7, 0):
            with self.assertRaises(actions.Refused, msg=value):
                self.act("scale", value=value)
        self.act("scale", value=6)
        with self.assertRaisesRegex(actions.Refused, "does not allow"):
            self.act("scale", "frontend", 3)
        with self.assertRaisesRegex(actions.Refused, "nothing"):
            actions.plan(self.repo, actions.parse_decision(decision("none")), POLICY, "prod", 1, "t")

    def test_source_trailer_is_kept_for_restart_and_not_for_rollback(self):
        source = actions.source_of(self.repo, "api", self.digests[2])
        self.assertIn(f"Source: {source}", self.act("restart", env="staging")["message"])
        self.assertNotIn("Source:", self.act("rollback", env="staging")["message"])
        self.assertNotIn("Source:", self.act("scale", value=3, env="staging")["message"])

    def test_settling(self):
        self.act("restart")
        done = actions.history(self.repo)
        when = done[0]["time"]
        self.assertGreater(actions.settling(done, "prod", when + 60, 12), 0)
        self.assertEqual(actions.settling(done, "prod", when + 800, 12), 0)
        self.assertEqual(actions.settling(done, "staging", when, 12), 0)

    def test_commit_refuses_a_second_file(self):
        change = actions.plan(self.repo, actions.parse_decision(decision("restart", "api")), POLICY, "prod", 1, "t")
        self.write("extra.txt", "x")
        with self.assertRaises(RuntimeError):
            actions.commit(self.repo, change)


def alert(n, state="firing", env="prod", severity="critical", start="2026-03-01T11:00Z"):
    return {"env": env, "alert": "APIDown", "severity": severity, "startsAt": start, "state": state,
            "endsAt": "2026-03-01T11:40Z" if state == "resolved" else "", "runbook": "none",
            "bundle": f"bundles/{env}/APIDown-{n:016x}-20260301T1100.json"}


class IncidentTest(unittest.TestCase):
    NOW = datetime.datetime(2026, 3, 1, 12, 0, tzinfo=datetime.timezone.utc)

    def made(self, *alerts, created="2026-03-01T11:05:00Z", number=3, **extra):
        return issue(BOT, incidents.alert_lines(alerts[0]), ["incident"], number=number, created_at=created,
                     comments=[item(BOT, f"{incidents.ALERT}\n{incidents.alert_lines(a)}") for a in alerts[1:]],
                     **extra)

    def route(self, alerts, issues):
        number, reopen, new = incidents.route("prod", alerts, issues, self.NOW, 24)
        return number, reopen, len(new)

    def test_one_issue_per_environment(self):
        a, b = alert(1), alert(2)
        self.assertEqual(self.route([a, b], []), (None, False, 2))
        self.assertEqual(self.route([a, b], [self.made(a)]), (3, False, 1))
        self.assertEqual(self.route([a, b], [self.made(a, state="CLOSED")]), (3, True, 1))
        old = self.made(a, created="2026-02-27T00:00:00Z", state="CLOSED")
        self.assertEqual(self.route([a, b], [old]), (None, False, 1))
        old["state"] = "OPEN"
        self.assertEqual(self.route([a, b], [old]), (3, False, 1))
        self.assertEqual(self.route([alert(2, env="staging")], [self.made(a)]), (None, False, 0))
        self.assertEqual(self.route([a, b], [self.made(a, b)]), (None, False, 0))

    def test_state_and_dispatch(self):
        a, b = alert(1), alert(2)
        both = self.made(a, b)
        self.assertEqual(incidents.state(both, [alert(1, "resolved"), b]), "firing")
        self.assertEqual(incidents.state(both, [alert(1, "resolved"), alert(2, "resolved")]), "resolved")
        self.assertEqual(incidents.state(both, []), "unknown")
        self.assertEqual(incidents.state(both, [alert(2, "resolved")]), "resolved")  # 1 is from before a restart
        self.assertEqual(incidents.state(both, [b]), "firing")

        def go(it, alerts, busy=False):
            return incidents.should_dispatch(it, alerts, POLICY, self.NOW, OWNER, busy)

        self.assertTrue(go(both, [a, b]))
        self.assertFalse(go(both, [a, b], busy=True))
        self.assertFalse(go(both, [alert(1, severity="warning"), alert(2, severity="warning")]))
        self.assertFalse(go(both, [alert(1, "resolved"), alert(2, "resolved")]))
        # warnings: two alerts always start it, two only when they are about api or frontend
        for name, app, starts in (("APILatencyBurnSlow", "", True), ("PodCrashLooping", "api", True),
                                  ("PodCrashLooping", "", False), ("ArgoCDAppDegraded", "", False),
                                  ("NodeMemoryLow", "api", False)):
            warning = {**alert(1, severity="warning"), "alert": name, "app": app}
            self.assertEqual(go(both, [warning]), starts, name)
        report = item(BOT, "<!-- rwp-agent:report {} -->\nx", at="2026-03-01T11:55:00Z")
        both["comments"].append(report)
        self.assertFalse(go(both, [a, b]))  # settling
        report["created_at"] = "2026-03-01T11:30:00Z"
        self.assertTrue(go(both, [a, b]))
        both["labels"].append("needs-human")
        self.assertFalse(go(both, [a, b]))
        both["comments"].append(item(ME, "try again", at="2026-03-01T11:45:00Z"))
        self.assertTrue(go(both, [a, b]))

    def test_record(self):
        report = item(BOT, '<!-- rwp-agent:report {"turns": 4, "cost_usd": 0.5} -->\nx\n\n'
                           "~~~~text\n# {{cost}} heading\n~~~~", at="2026-03-01T11:20:00Z")
        it = self.made(alert(1))
        it["comments"].append(report)
        done = [{"issue": 3, "env": "prod", "action": "rollback", "target": "api", "value": "sha256:" + "a" * 64,
                 "commit": "c" * 40, "time": 1772364000}]
        template = (ROOT / "docs/templates/incident-record.md").read_text()
        key, text = incidents.record(template, it, [alert(1, "resolved")], done, "resolved by agent", self.NOW)
        self.assertEqual(key, "records/prod/2026-03-01-issue-3.md")
        for wanted in ("rollback api", "alerts resolved", "4 turns, 0.50 USD", "(detect): 5 min",
                       "resolved: 40 min", "    # {{cost}} heading"):
            self.assertIn(wanted, text)

    def test_index_objects_are_checked(self):
        runbooks = "https://example.test/docs/runbooks/"
        good = {**alert(1), "runbook": runbooks + "api-down.md"}
        self.assertEqual(incidents.valid_alert(good, runbooks)["runbook"], good["runbook"])
        self.assertEqual(incidents.valid_alert({**good, "app": "kyverno"}, runbooks)["app"], "")
        for key, value in (("alert", "a b"), ("severity", "@x"), ("bundle", "bundles/prod/../x"),
                           ("state", "other"), ("env", "staging")):
            self.assertIsNone(incidents.valid_alert({**good, key: value}, runbooks), key)


if __name__ == "__main__":
    unittest.main()
