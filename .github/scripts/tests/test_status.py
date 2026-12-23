"""python3 -I -B .github/scripts/tests/test_status.py

An issue's status is set by workflow code with fixed words, never by a model or its output."""
import pathlib
import re
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".github/scripts"))
sys.dont_write_bytecode = True
import agent_cli  # noqa: E402
import staging  # noqa: E402

WORDS = {"Todo", "In progress", "In review"}


class Test(unittest.TestCase):
    def test_only_fixed_words(self):
        found = 0
        for path in (ROOT / ".github/scripts").glob("*.py"):
            for call in re.findall(r"(?<!def )set_status\((.*)\)$", path.read_text(), re.M):
                found += 1
                value = call.split(", ", 1)[1]
                self.assertEqual(re.sub(r'"(Todo|In progress|In review)"| if phase == "failed" else ', "", value), "", call)
        self.assertGreater(found, 5)

    def test_the_job_with_the_model_cannot_write_issues(self):
        text = (ROOT / ".github/workflows/agent.yml").read_text()
        think = re.search(r"^  think:\n(.*?)(?=^  [a-z-]+:\n)", text, re.M | re.S)[1]
        self.assertNotRegex(think, r"issues: write|contents: write")

    def test_the_status_follows_the_staging_session(self):
        state = {"number": 4, "phase": "up", "mode": "auto", "at": staging.datetime.datetime.now(staging.datetime.timezone.utc),
                 "commit": "a" * 40, "body": "", "status": "Backlog"}
        for phase, status in (("up", "In progress"), ("stopping", "In progress"), ("failed", "Todo"), ("down", None)):
            with mock.patch.object(agent_cli, "repo_api"), mock.patch.object(agent_cli, "set_status") as told, \
                    mock.patch.dict("os.environ", GITHUB_REPOSITORY_OWNER="x"):
                staging.change(state, phase, "auto", "a" * 40, "text")
            self.assertEqual([c.args for c in told.call_args_list], [(4, status)] if status else [], phase)

    def test_a_refusal_by_github_stops_nothing(self):
        with mock.patch.object(agent_cli, "repo_api", side_effect=OSError("no")):
            agent_cli.set_status(1, "Todo")


if __name__ == "__main__":
    unittest.main()
