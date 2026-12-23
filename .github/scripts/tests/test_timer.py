"""python3 -I -B .github/scripts/tests/test_timer.py"""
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

BOT = {"id": promote_gate.BOT_ID}
SHA = "a" * 40


def session(phase, state="open"):
    return {"number": 1, "user": BOT, "state": state,
            "body": f"<!-- rwp-staging:{phase} auto 2026-01-01T00:00:00Z {SHA} -->"}


class Test(unittest.TestCase):
    def run_main(self, differs=(False, False), sessions=(), pulls=(), issues=(), comments=(), reviewers=None):
        """The outputs of main() with this state of the repository."""
        def pages(path):
            if path.startswith("/pulls"):
                return list(pulls)
            return list(comments if path.endswith("/comments") else issues)

        def api(method, path, body=None):
            self.assertEqual(method, "GET")
            if "status=waiting" in path:
                return {"workflow_runs": [] if reviewers is None else [{"id": 7}]}
            self.assertIn("/runs/7/pending_deployments", path)
            return [{"reviewers": reviewers}]

        out = {}
        gate = {"side_effect": differs} if isinstance(differs, Exception) else {"return_value": differs}
        with mock.patch.object(promote_gate, "differs", **gate), \
                mock.patch.object(staging, "sessions", return_value=list(sessions)), \
                mock.patch.object(agent_cli, "pages", pages), mock.patch.object(agent_cli, "repo_api", api), \
                mock.patch.object(agent_cli, "output", lambda **values: out.update(values)):
            timer.main()
        return out["staging"], out["promote"]

    def test_nothing_waits(self):
        self.assertEqual(self.run_main(), ("false", "false"))
        self.assertEqual(self.run_main(sessions=[session("up", "closed")]), ("false", "false"))

    def test_a_new_version_starts_both(self):
        self.assertEqual(self.run_main(differs=(True, False)), ("true", "true"))
        self.assertEqual(self.run_main(differs=(False, True)), ("true", "true"))

    def test_an_open_session_starts_staging_only(self):
        for phase in ("starting", "up", "stopping", "failed"):
            self.assertEqual(self.run_main(sessions=[session(phase)]), ("true", "false"))

    def test_an_open_promotion(self):
        ours = {"user": BOT, "head": {"ref": "promote/abc"}}
        self.assertEqual(self.run_main(pulls=[ours]), ("false", "true"))
        self.assertEqual(self.run_main(pulls=[{**ours, "user": {"id": 5}}]), ("false", "false"))

    def test_an_issue_whose_change_is_merged(self):
        said = {"user": BOT, "created_at": "2026-01-01T00:00:00Z", "body": f"<!-- rwp-code:merged {SHA} -->"}
        self.assertEqual(self.run_main(issues=[{"number": 3}], comments=[said]), ("false", "true"))
        self.assertEqual(self.run_main(issues=[{"number": 3}]), ("false", "false"))

    def test_only_a_run_that_waits_for_a_person(self):
        self.assertEqual(self.run_main(reviewers=[{"type": "User"}]), ("false", "true"))
        self.assertEqual(self.run_main(reviewers=[]), ("false", "false"))

    def test_an_error_starts_them(self):
        self.assertEqual(self.run_main(differs=OSError("no answer")), ("true", "true"))


if __name__ == "__main__":
    unittest.main()
