"""python3 -I -B .github/scripts/tests/test_promote.py"""
import datetime
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import promote_gate as gate  # noqa: E402

NOW = datetime.datetime(2026, 3, 1, 12, tzinfo=datetime.timezone.utc)
COMMIT = "a" * 40
VERSIONS = {"loki": "1.2.3"}


def report(**changed):
    app = {"sync": "Synced", "health": "Healthy", "phase": "Succeeded", "revision": COMMIT}
    apps = {name: dict(app) for name in ("rwp-staging", "api", "frontend")}
    apps["loki"] = {**app, "revision": "1.2.3"}
    for name, value in changed.items():
        apps[name.replace("_", "-")] = {**apps.get(name.replace("_", "-"), app), **value}
    return {"env": "staging", "time": "2026-03-01T11:59:00Z", "apps": apps}


def incident(number=1, state="closed", env="staging", created="2026-03-01T01:00:00Z", closed="2026-03-01T02:00:00Z"):
    return {"number": number, "state": state, "labels": [{"name": "incident"}, {"name": f"env:{env}"}],
            "created_at": created, "closed_at": None if state == "open" else closed}


def facts(**changed):
    base = {"differs": True, "manual": False, "soak_minutes": 60, "auto_promote": False, "dependencies_only": True,
            "verified": {"state": "success", "login": "github-actions[bot]", "at": "2026-03-01T10:00:00Z"},
            "issues": [incident()], "rollback": None, "forced": []}
    return {**base, **changed}


class RolledOutTest(unittest.TestCase):
    def why(self, document, contains=lambda r: True):
        return gate.rolled_out(document, "staging", VERSIONS, contains, NOW)

    def test(self):
        self.assertIsNone(self.why(report()))
        for bad in (report(api={"health": "Progressing"}), report(api={"sync": "OutOfSync"}),
                    report(rwp_staging={"phase": "Running"}), report(loki={"revision": "1.2.2"}),
                    report(api={"revision": "1.0.0"}), {**report(), "time": "2026-03-01T11:00:00Z"},
                    {**report(), "env": "prod"}, {**report(), "apps": {}}, {}, {"env": "staging", "time": 1},
                    report(grafana={"health": "Degraded"})):
            self.assertIsNotNone(self.why(bad), bad)
        self.assertIsNotNone(self.why(report(), contains=lambda r: False))


class DecideTest(unittest.TestCase):
    def decision(self, **changed):
        return gate.decide(facts(**changed), NOW)[0]

    def test_go_and_nothing(self):
        self.assertEqual(self.decision(), "go")
        self.assertEqual(self.decision(dependencies_only=False, auto_promote=True), "go")
        self.assertEqual(self.decision(differs=False), "nothing")

    def test_blocks(self):
        verified = facts()["verified"]
        for changed in (
                {"verified": None}, {"verified": {**verified, "at": "2026-03-01T11:30:00Z"}},
                {"issues": [incident(state="open", env="prod")]}, {"issues": [incident(state="open")]},
                {"issues": [incident(state="open")], "rollback": "rolled back"}):
            self.assertEqual(self.decision(**changed), "blocked", changed)

    def test_what_only_a_person_or_a_new_version_changes(self):
        verified = facts()["verified"]
        for changed in (
                {"verified": {**verified, "state": "failure"}}, {"verified": {**verified, "login": "someone"}},
                {"dependencies_only": False}, {"rollback": "rolled back"},
                {"issues": [incident(created="2026-03-01T10:30:00Z", closed="2026-03-01T10:40:00Z")]}):
            self.assertEqual(self.decision(**changed), "waits", changed)

    def test_the_owners_click_still_needs_verification(self):
        self.assertEqual(self.decision(manual=True, rollback="x", issues=[incident(state="open")]), "go")
        self.assertEqual(self.decision(manual=True, verified=None), "blocked")
        self.assertEqual(self.decision(manual=True, verified={**facts()["verified"], "state": "failure"}), "waits")

    def test_the_label_skips_the_soak_and_nothing_else(self):
        fresh = {**facts()["verified"], "at": "2026-03-01T11:59:00Z"}
        self.assertEqual(self.decision(verified=fresh), "blocked")
        self.assertEqual(self.decision(verified=fresh, forced=[7], dependencies_only=False), "go")
        self.assertEqual(self.decision(forced=[7], issues=[incident(state="open", env="prod")]), "go")
        for changed in ({"verified": None}, {"verified": {**fresh, "state": "failure"}}, {"rollback": "x"},
                        {"issues": [incident(state="open")]},
                        {"issues": [incident(created="2026-03-01T10:30:00Z", closed="2026-03-01T10:40:00Z")]}):
            self.assertIn(self.decision(forced=[7], **changed), ("blocked", "waits"), changed)

    def test_who_asked(self):
        def event(actor, at="2026-03-01T10:00:00Z", name="promote:now", kind="labeled"):
            return {"event": kind, "label": {"name": name}, "actor": actor and {"id": actor}, "created_at": at}
        self.assertEqual(gate.asked_at([event(5)], 5), "2026-03-01T10:00:00Z")
        for events in ([], [event(6)], [event(None)], [event(5, name="bug")], [event(5, kind="unlabeled")],
                       [event(5), event(6, at="2026-03-01T11:00:00Z")]):
            self.assertIsNone(gate.asked_at(events, 5), events)

    def test_which_change(self):
        def told(sha, user=gate.BOT_ID, at="2026-03-01T10:00:00Z"):
            return {"body": f"<!-- rwp-code:merged {sha} -->\nMerged", "user": {"id": user}, "created_at": at}
        tasks = [{"body": "incident: 7\nx", "comments": [told("b" * 40)]}, {"body": "incident: 71", "comments": [told("c" * 40)]}]
        self.assertEqual(gate.merged_change(3, lambda n: [told(COMMIT)], tasks), COMMIT)
        self.assertEqual(gate.merged_change(7, lambda n: [], tasks), "b" * 40)
        self.assertIsNone(gate.merged_change(3, lambda n: [told(COMMIT, user=1)], tasks))

    def test_only_merges_of_the_renovate_app(self):
        def pull(user, sha=COMMIT, merged="2026-01-01T00:00:00Z"):
            return {"user": {"id": user, "login": "renovate[bot]"}, "merge_commit_sha": sha, "merged_at": merged}

        self.assertTrue(gate.renovate_only([COMMIT], lambda c: [pull(gate.RENOVATE_ID)]))
        for pulls in ([], [pull(1)], [pull(gate.RENOVATE_ID, "b" * 40)], [pull(gate.RENOVATE_ID, merged=None)]):
            self.assertFalse(gate.renovate_only([COMMIT], lambda c: pulls))
        self.assertFalse(gate.renovate_only([], lambda c: []))


class RollbackTest(unittest.TestCase):
    """The block on real commits in a scratch repository."""

    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        self.git("init", "-q")
        for app in ("api", "frontend"):
            (self.repo / f"gitops/apps/{app}/envs").mkdir(parents=True)
        self.commit("start", "1")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.test",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def commit(self, message, digit, env="prod"):
        for app in ("api", "frontend"):
            (self.repo / f"gitops/apps/{app}/envs/{env}.yaml").write_text(f"image:\n  digest: sha256:{digit * 64}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def test_blocks_until_a_person_promotes(self):
        self.assertIsNone(gate.rollback_block(self.repo))
        trailers = "\n".join(f"Agent-{k}: {v}" for k, v in (
            ("Issue", 4), ("Env", "staging"), ("Action", "rollback"), ("Target", "api"), ("Value", "x")))
        self.commit(f"agent: rollback\n\n{trailers}", "2", env="staging")
        self.assertIsNotNone(gate.rollback_block(self.repo))
        self.assertIsNone(gate.rollback_block(self.repo, fixed=lambda r: r["issue"] == 4))
        self.commit("deploy(prod): promote", "3")
        self.assertIsNone(gate.rollback_block(self.repo))

    def test_what_a_promotion_would_bring(self):
        versions = self.repo / "gitops/platform/versions"
        versions.mkdir(parents=True)

        def write(env, version):
            (versions / f"{env}.yaml").write_text(f"charts:\n  loki: {{repo: r, name: loki, version: {version}}}\n")

        def head():
            return subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True,
                                  text=True, check=True).stdout.strip()

        def release(source_file, digit):
            (self.repo / source_file).write_text(digit)
            self.git("add", "-A")
            self.git("commit", "-q", "-m", f"change {source_file}")
            source = head()
            self.commit(f"deploy(staging)\n\nSource: {source}", digit, env="staging")
            return source

        write("staging", "1.0.0")
        write("prod", "1.0.0")
        release("main.go", "2")
        self.commit("deploy(prod)", "2")
        self.assertEqual(gate.changes(self.repo), [])
        second = release("main.go", "3")
        self.assertEqual(gate.changes(self.repo), [second])
        write("staging", "1.1.0")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chart")
        self.assertEqual(gate.changes(self.repo), sorted([second, head()]))
        write("prod", "0.0.1")  # no staging version ever looked like this
        self.assertIsNone(gate.changes(self.repo))


if __name__ == "__main__":
    unittest.main()
