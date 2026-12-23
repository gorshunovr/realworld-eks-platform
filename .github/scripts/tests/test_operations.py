"""python3 -I -B .github/scripts/tests/test_operations.py"""
import datetime
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import gate_filter as gate  # noqa: E402
import operations as ops  # noqa: E402

OWNER = 34521622
ME = {"id": OWNER, "type": "User"}
BOT = {"id": gate.BOT_ID, "type": "Bot"}
STRANGER = {"id": 999, "type": "User"}
NOW = datetime.datetime(2026, 3, 1, 12, tzinfo=datetime.timezone.utc)
CUT = "2026-03-01T12:00:00Z"


def issue(author=ME, body="restore staging after the load test", labels=("agent:build",), comments=(),
          title="database", **extra):
    return {"number": 7, "title": title, "body": body, "author": author, "labels": list(labels),
            "comments": list(comments), "created_at": "2026-03-01T10:00:00Z", "edited_at": None,
            "editor": None, **extra}


def said(author, body):
    return {"author": author, "body": body, "created_at": "2026-03-01T11:00:00Z", "edited_at": None, "editor": None}


def answer(operation="restore", env="staging", source="latest-dump", time=None, **extra):
    return json.dumps({"operation": operation, "env": env, "source": source, "time": time, **extra})


class ParseTest(unittest.TestCase):
    def test_good(self):
        self.assertEqual(ops.parse(answer(), NOW)["source"], "latest-dump")
        ops.parse(answer("backup", "prod", None), NOW)
        ops.parse(answer(source="point-in-time", time="2026-03-01T11:00Z"), NOW)
        ops.parse(f"```json\n{answer()}\n```", NOW)

    def test_refused(self):
        for text in ("restore staging", "[]", "{}", answer(extra=1), answer("drop"), answer(env="dev"),
                     answer(env=["staging"]), answer(source="s3://x/y.dump"), answer("backup"),
                     answer(time="2026-03-01T11:00Z"), answer(source="point-in-time"),
                     answer(source="point-in-time", time="yesterday"),
                     answer(source="point-in-time", time="2027-01-01T00:00Z"),
                     answer(source="point-in-time", time="2026-99-99T99:99Z"),
                     answer(source="point-in-time", time="2026-03-01T11:00Z\n$(rm)"), "[" * 100000):
            with self.assertRaises(ops.Refused, msg=text[:80]):
                ops.parse(text, NOW)


class CheckTest(unittest.TestCase):
    def check(self, it, decision=None, up=("staging", "prod"), restore=("staging",)):
        ops.check(decision or ops.parse(answer(), NOW), it, OWNER, CUT, up, restore)

    def refused(self, it, **kwargs):
        with self.assertRaises(ops.Refused):
            self.check(it, **kwargs)

    def test_the_owners_issue(self):
        self.check(issue())
        self.check(issue(body="and now?", comments=[said(ME, "restore staging")]))

    def test_incidents_alerts_and_strangers_never(self):
        backup = ops.parse(answer("backup", source=None), NOW)
        for it in (issue(BOT, labels=["incident", "env:staging"]), issue(BOT), issue(STRANGER),
                   issue(labels=["incident"]), issue(labels=["code-task"]),
                   issue(edited_at="2026-03-01T11:00:00Z", editor=STRANGER)):
            self.assertIsNotNone(ops.forbidden(it, OWNER, CUT))
            self.refused(it)
            self.refused(it, decision=backup)

    def test_environment_and_switches(self):
        self.refused(issue(), up=("prod",))
        self.refused(issue(), restore=())
        self.refused(issue(), decision=ops.parse(answer(env="prod"), NOW), restore=("staging", "prod"))
        self.refused(issue(body="restore it", comments=[said(STRANGER, "staging")]))
        self.check(issue(body="back up production"), decision=ops.parse(answer("backup", "prod", None), NOW))

    def test_one_operation_per_issue(self):
        self.refused(issue(comments=[said(BOT, f"{ops.MARKER}started -->\nx")]))
        self.check(issue(comments=[said(STRANGER, f"{ops.MARKER}started -->\nx")]))


class FileTest(unittest.TestCase):
    def test_file_and_report(self):
        self.assertFalse(ops.running(ops.EMPTY))
        ident, content = ops.render(ops.parse(answer(), NOW), 7, NOW)
        self.assertEqual(ident, "20260301120000-7")
        self.assertTrue(ops.running(content))
        report = {"source": "postgres/2026/03/01/021700Z.dump", "source_time": "2026-03-01T02:00:00+00:00",
                  "safety": f"pre-restore/{ident}.dump", "stopped_at": "2026-03-01T12:03:00Z",
                  "restored_at": "2026-03-01T12:03:09Z", "tables": {"public.users": [9, 5], "@x|<img>": [1, 1]}}
        text = ops.describe(report, {"operation": "restore", "env": "staging"}, NOW)
        self.assertIn("10 h 0 min", text)
        self.assertIn("| public.users | 9 | 5 |", text)
        self.assertNotIn("<img>", text)
        with self.assertRaises(ops.Refused):
            ops.describe({**report, "source": "@everyone"}, {"operation": "restore", "env": "staging"}, NOW)


if __name__ == "__main__":
    unittest.main()
