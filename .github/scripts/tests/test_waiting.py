"""python3 -I -B .github/scripts/tests/test_waiting.py"""
import os
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import agent_cli  # noqa: E402
import waiting  # noqa: E402

STATE = ("a" * 40, "2026-01-01T00:00:00Z")


class Test(unittest.TestCase):
    def run_main(self, decision, issues=(), verified=STATE[1]):
        """What main() did: "open", "close"."""
        did = []

        def api(method, path, body=None):
            did.append("open" if (method, path) == ("POST", "/issues") else "close")
            if did[-1] == "open":
                made = {"number": 2, "user": {"id": waiting.BOT_ID}, "body": body["body"]}
                self.assertEqual(waiting.notices([made]), {2: (STATE[0], verified or "-")})
                self.assertEqual((body["labels"], body["assignees"]), (["needs-human"], ["o"]))
            return {"number": 2}

        env = {"DECISION": decision, "WHY": "why", "COMMIT": STATE[0], "VERIFIED": verified,
               "GITHUB_REPOSITORY": "o/r", "GITHUB_REPOSITORY_OWNER": "o"}
        with mock.patch.dict(os.environ, env), mock.patch.object(agent_cli, "pages", lambda path: list(issues)), \
                mock.patch.object(agent_cli, "repo_api", api), mock.patch.object(agent_cli, "comment"), \
                mock.patch.object(agent_cli, "set_status"):
            waiting.main()
        return did

    def notice(self, state=STATE, user=waiting.BOT_ID):
        return {"number": 1, "user": {"id": user}, "body": waiting.text(state, "why", "o/r", "o")}

    def test_tells_once(self):
        self.assertEqual(self.run_main("waits"), ["open"])
        self.assertEqual(self.run_main("waits", verified=""), ["open"])
        self.assertEqual(self.run_main("waits", [self.notice()]), [])

    def test_closes_when_out_of_date(self):
        for decision in ("go", "blocked", "nothing"):
            self.assertEqual(self.run_main(decision, [self.notice()]), ["close"])
            self.assertEqual(self.run_main(decision), [])
        self.assertEqual(self.run_main("waits", [self.notice(("b" * 40, STATE[1]))]), ["close", "open"])

    def test_only_our_own_issues(self):
        self.assertEqual(self.run_main("nothing", [self.notice(user=5), {**self.notice(), "pull_request": {}}]), [])

    def test_no_decision(self):
        with self.assertRaises(SystemExit):
            self.run_main("")


if __name__ == "__main__":
    unittest.main()
