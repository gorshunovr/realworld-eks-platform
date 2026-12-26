"""python3 -I -B .github/scripts/tests/test_timer.py"""
import datetime
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".github/scripts"))
sys.dont_write_bytecode = True
import agent_cli  # noqa: E402
import promote_gate  # noqa: E402
import staging  # noqa: E402
import timer  # noqa: E402
import waiting  # noqa: E402

BOT = {"id": promote_gate.BOT_ID}
SHA = "a" * 40


def session(phase, state="open"):
    return {"number": 1, "user": BOT, "state": state,
            "body": f"<!-- rwp-staging:{phase} auto 2026-01-01T00:00:00Z {SHA} -->"}


TESTED = "2026-01-01T01:00:00Z"
NOTICE = {"number": 9, "user": BOT, "body": waiting.text((SHA, TESTED), "why", "o/r", "o")}


class Test(unittest.TestCase):
    def run_main(self, differs=(False, False), status=None, sessions=(), pulls=(), issues=(), comments=(),
                 notices=(), reviewers=None, waits_for=5, in_prod=False):
        """The outputs of main() with this state of the repository."""
        since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=waits_for)

        def pages(path):
            if path.startswith("/pulls"):
                return list(pulls)
            if path == waiting.LIST:
                return list(notices)
            if "labels=incident" in path:
                return []
            return list(comments if path.endswith("/comments") else issues)

        def api(method, path, body=None):
            self.assertEqual(method, "GET")
            if path.endswith("/statuses?per_page=100"):
                return [{"context": "staging-verified", "state": status, "creator": BOT, "created_at": TESTED}] if status else []
            if "status=waiting" in path:
                return {"workflow_runs": [] if reviewers is None else [{"id": 7, "updated_at": since.isoformat()}]}
            if "/actions/runs?status=" in path:
                return {"workflow_runs": []}
            self.assertIn("/runs/7/pending_deployments", path)
            return [{"reviewers": reviewers}]

        out = {}
        gate = {"side_effect": differs} if isinstance(differs, Exception) else {"return_value": differs}
        with mock.patch.object(promote_gate, "differs", **gate), \
                mock.patch.object(promote_gate, "git", return_value=TESTED), \
                mock.patch.object(promote_gate, "staging_source", return_value=SHA), \
                mock.patch.object(staging, "newest", return_value=SHA), \
                mock.patch.object(timer, "in_prod", return_value=in_prod), \
                mock.patch.object(staging, "sessions", return_value=list(sessions)), \
                mock.patch.object(agent_cli, "pages", pages), mock.patch.object(agent_cli, "repo_api", api), \
                mock.patch.object(agent_cli, "output", lambda **values: out.update(values)):
            timer.main()
        return out["staging"], out["promote"]

    def test_nothing_waits(self):
        self.assertEqual(self.run_main(), ("false", "false"))
        self.assertEqual(self.run_main(sessions=[session("up", "closed")]), ("false", "false"))

    def test_a_new_version_is_tested_first_and_then_promoted(self):
        self.assertEqual(self.run_main(differs=(True, False)), ("true", "false"))
        self.assertEqual(self.run_main(differs=(False, True)), ("true", "false"))
        for status in ("success", "failure"):
            self.assertEqual(self.run_main(differs=(True, False), status=status), ("false", "true"))

    def test_no_run_while_the_owner_was_told(self):
        self.assertEqual(self.run_main(differs=(True, False), status="success", notices=[NOTICE]), ("false", "false"))
        ours = {"user": BOT, "head": {"ref": "promote/abc"}}
        self.assertEqual(self.run_main(differs=(True, False), status="success", notices=[NOTICE], pulls=[ours]),
                         ("false", "false"))

    def test_an_outdated_notice(self):
        old = {**NOTICE, "body": waiting.text((SHA, "2025-01-01T00:00:00Z"), "why", "o/r", "o")}
        self.assertEqual(self.run_main(differs=(True, False), status="success", notices=[old]), ("false", "true"))
        self.assertEqual(self.run_main(notices=[NOTICE]), ("false", "true"))
        self.assertEqual(self.run_main(notices=[{**NOTICE, "user": {"id": 5}}]), ("false", "false"))

    def test_an_open_session_starts_staging_only(self):
        for phase in ("starting", "up", "stopping"):
            self.assertEqual(self.run_main(sessions=[session(phase)]), ("true", "false"))
        self.assertEqual(self.run_main(sessions=[session("failed")]), ("false", "false"))

    def test_an_open_promotion(self):
        ours = {"user": BOT, "head": {"ref": "promote/abc"}}
        self.assertEqual(self.run_main(pulls=[ours]), ("false", "true"))
        self.assertEqual(self.run_main(pulls=[{**ours, "user": {"id": 5}}]), ("false", "false"))

    def test_an_issue_whose_change_is_merged(self):
        said = {"user": BOT, "created_at": "2026-01-01T00:00:00Z", "body": f"<!-- rwp-code:merged {SHA} -->"}
        late = {**said, "body": f"<!-- rwp-progress:late {SHA} -->"}
        self.assertEqual(self.run_main(issues=[{"number": 3}], comments=[said]), ("false", "true"))
        self.assertEqual(self.run_main(issues=[{"number": 3}], comments=[said, late]), ("false", "false"))
        self.assertEqual(self.run_main(issues=[{"number": 3}], comments=[said, late], in_prod=True), ("false", "true"))
        self.assertEqual(self.run_main(issues=[{"number": 3}]), ("false", "false"))

    def test_only_a_run_that_began_to_wait_for_a_person(self):
        self.assertEqual(self.run_main(reviewers=[{"type": "User"}]), ("false", "true"))
        self.assertEqual(self.run_main(reviewers=[{"type": "User"}], waits_for=60), ("false", "false"))
        self.assertEqual(self.run_main(reviewers=[]), ("false", "false"))

    def test_an_error_starts_them(self):
        self.assertEqual(self.run_main(differs=OSError("no answer")), ("true", "true"))


if __name__ == "__main__":
    unittest.main()
