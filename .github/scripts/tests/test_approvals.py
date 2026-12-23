"""python3 -I -B .github/scripts/tests/test_approvals.py"""
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".github/scripts"))
sys.dont_write_bytecode = True
import agent_cli  # noqa: E402
import approvals  # noqa: E402

RUN = {"id": 7, "name": "Infra", "html_url": "https://example.test/7", "head_sha": "a" * 40}
JOBS = [{"name": "envs", "status": "completed"}, {"name": "auto (prod)", "status": "waiting"}]


def wait(env, *reviewers):
    return {"environment": {"name": env}, "reviewers": list(reviewers)}


class Test(unittest.TestCase):
    def test_one_comment_per_run_and_job(self):
        pending = [wait("infra-prod", {"type": "User"})]
        [(mark, text)] = approvals.due(RUN, JOBS, pending, [])
        self.assertIn("auto (prod)", text)
        self.assertIn(RUN["html_url"], text)
        self.assertEqual(approvals.due(RUN, JOBS, pending, [f"{mark}\n@o {text}"]), [])
        later = [{"name": "apply (prod)", "status": "waiting"}]
        self.assertEqual(len(approvals.due(RUN, later, pending, [mark])), 1)

    def test_a_timer_is_not_a_person(self):
        self.assertEqual(approvals.due(RUN, JOBS, [wait("timer")], []), [])

    def run_main(self, comments, pulls):
        def api(method, path, body=None):
            self.assertEqual(method, "GET")
            for part, answer in (("status=waiting", {"workflow_runs": [RUN]}), ("pending", [wait("infra-prod", {})]),
                                 ("/pulls", pulls), ("/jobs", {"jobs": JOBS})):
                if part in path:
                    return answer
            self.fail(path)
        with mock.patch.object(agent_cli, "repo_api", api), mock.patch.object(agent_cli, "pages", lambda path: comments), \
                mock.patch.object(agent_cli, "comment") as said, mock.patch.dict("os.environ", GITHUB_REPOSITORY_OWNER="o"), \
                self.assertRaises(SystemExit) as end:
            approvals.main()
        self.assertFalse(end.exception.code)
        return said.call_args_list

    def test_whole_run(self):
        pull = {"number": 50, "merge_commit_sha": RUN["head_sha"], "head": {"sha": "b" * 40}}
        [call] = self.run_main([], [pull])
        self.assertEqual(call.args[0], 50)
        self.assertRegex(call.args[1], r"\A<!-- rwp-approval:7 auto \(prod\) -->\n@o \*\*Waiting for your approval")
        # Only the bot's own comment counts as told: anyone can copy the marker.
        copied = {"user": {"id": 1}, "body": call.args[1]}
        self.assertEqual(len(self.run_main([copied], [pull])), 1)
        self.assertEqual(self.run_main([{**copied, "user": {"id": approvals.BOT_ID}}], [pull]), [])
        self.assertEqual(self.run_main([], []), [])


if __name__ == "__main__":
    unittest.main()
