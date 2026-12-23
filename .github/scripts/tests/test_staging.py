"""python3 -I -B .github/scripts/tests/test_staging.py"""
import datetime
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import staging  # noqa: E402

NOW = datetime.datetime(2026, 3, 1, 12, tzinfo=datetime.timezone.utc)
A, B = "a" * 40, "b" * 40


def ago(minutes):
    return NOW - datetime.timedelta(minutes=minutes)


def session(phase="up", mode="auto", minutes=100, commit=A):
    return {"number": 1, "phase": phase, "mode": mode, "at": ago(minutes), "commit": commit}


def facts(**changed):
    return {"commit": B, "committed": ago(90), "differs": True, "testable": True, "verified": None,
            "working": [], "incident": False, **changed}


def tested(state="success", minutes=60):
    return {"state": state, "at": ago(minutes)}


class AutomaticTest(unittest.TestCase):
    def do(self, state, **changed):
        return staging.automatic(state, facts(**changed), NOW)[0]

    def test_start(self):
        self.assertEqual(self.do(None), "up")
        self.assertEqual(self.do(session("down")), "up")
        for changed in ({"differs": False}, {"testable": False}, {"working": ["a build"]}, {"verified": tested()},
                        {"verified": tested("failure")}):
            self.assertEqual(self.do(None, **changed), "", changed)
        # one try per version, also after a person stopped it
        self.assertEqual(self.do(session("down", commit=B)), "")
        self.assertEqual(self.do(session("failed")), "")

    def test_stays_while_used(self):
        for changed in ({"working": ["an agent"]}, {"incident": True}, {}, {"verified": tested()},
                        {"differs": False, "verified": tested(minutes=10)}):
            self.assertEqual(self.do(session(), **changed), "", changed)
        self.assertEqual(self.do(session(minutes=10), differs=False), "")

    def test_stop(self):
        for changed in ({"differs": False}, {"verified": tested("failure")}, {"committed": ago(300), "verified": tested(minutes=250)}):
            self.assertEqual(self.do(session(minutes=300), **changed), "down", changed)
        self.assertEqual(self.do(session(minutes=130), committed=ago(130)), "down")

    def test_manual_is_never_stopped(self):
        self.assertEqual(self.do(session(mode="manual", minutes=9999), differs=False), "")

    def test_stuck(self):
        self.assertEqual(self.do(session("starting", minutes=60)), "")
        self.assertEqual(self.do(session("stopping", minutes=200)), "stuck")


class ByHandTest(unittest.TestCase):
    def test(self):
        for action, state, wanted in (("up", None, "up"), ("up", session(), "keep"), ("up", session("failed"), "up"),
                                      ("down", session(), "down"), ("down", None, "down"),
                                      ("down", session("starting"), "refuse"), ("up", session("stopping"), "refuse")):
            self.assertEqual(staging.by_hand(action, state)[0], wanted, (action, state))
        do, why = staging.by_hand("down", session(), ["an agent", "a build"])
        self.assertEqual(do, "refuse")
        self.assertIn("an agent and a build is running", why)


class ParseTest(unittest.TestCase):
    def issue(self, number=5, user=staging.BOT_ID, state="open", phase="up"):
        return {"number": number, "state": state, "user": {"id": user}, "body": staging.body(phase, "auto", A)}

    def test(self):
        self.assertEqual(staging.parse([self.issue()])["phase"], "up")
        self.assertEqual(staging.parse([self.issue(state="closed")])["phase"], "down")
        self.assertEqual(staging.parse([self.issue(4), self.issue(6, phase="starting")])["phase"], "starting")
        explained = {**self.issue(), "body": staging.body("up", "auto", A, NOW, "an incident is open")}
        self.assertEqual(staging.parse([explained])["at"], NOW)
        self.assertIn("No: an incident is open", explained["body"])
        self.assertIsNone(staging.parse([self.issue(user=1)]))
        self.assertIsNone(staging.parse([{**self.issue(), "body": "text"}]))


if __name__ == "__main__":
    unittest.main()
