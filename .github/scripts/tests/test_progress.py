"""python3 -I -B .github/scripts/tests/test_progress.py"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import progress  # noqa: E402

A, B = "a" * 40, "b" * 40


def said(text, user=progress.BOT_ID):
    return {"body": text, "user": {"id": user}, "created_at": "2026-03-01T10:00:00Z"}


class Test(unittest.TestCase):
    def test_read(self):
        merged, told = f"<!-- rwp-code:merged {A} -->\nMerged", f"<!-- rwp-progress:staging {A} -->\nx"
        self.assertEqual(progress.read([said("hello")]), (None, None, set()))
        self.assertEqual(progress.read([said(merged, user=1)]), (None, None, set()))
        self.assertEqual(progress.read([said(merged), said(told)]), (A, "2026-03-01T10:00:00Z", {"staging"}))
        # a second change of the same issue starts again
        self.assertEqual(progress.read([said(merged), said(told), said(merged.replace(A, B))]), (B, "2026-03-01T10:00:00Z", set()))

    def test_step(self):
        def step(told=(), **facts):
            return progress.step({"live": False, "staged": True, "tested": None, "hours": 1, **facts}, set(told))
        self.assertIsNone(step(staged=False))
        self.assertEqual(step(), "staging")
        self.assertIsNone(step(["staging"]))
        self.assertEqual(step(["staging"], tested="success"), "passed")
        self.assertIsNone(step(["staging", "passed"], tested="success"))
        self.assertEqual(step(["staging"], tested="failure"), "failed")
        self.assertEqual(step(["failed"], tested="success"), "passed")
        self.assertIsNone(step(["passed"]))  # tested again for a newer version
        self.assertEqual(step(["passed"], live=True), "live")
        self.assertEqual(step(staged=False, hours=6), "late")  # the build never came
        self.assertEqual(step(["staging", "passed"], tested="success", hours=6), "late")
        self.assertIsNone(step(["staging", "late"], hours=9))
        self.assertEqual(step(["late"], live=True, hours=9), "live")
        self.assertIsNone(step(["live"], live=True))


if __name__ == "__main__":
    unittest.main()
