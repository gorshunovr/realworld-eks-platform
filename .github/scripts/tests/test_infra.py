"""python3 -I -B .github/scripts/tests/test_infra.py"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
from infra_classify import ALLOWED, classify  # noqa: E402


def change(kind, actions, before=None, after=None, unknown=None, address=None, mode="managed", **extra):
    return {"address": address or f"{kind}.this", "type": kind, "mode": mode,
            "change": {"actions": actions, "before": before, "after": after or {},
                       "after_unknown": unknown or {}, **extra}}


def plan(*changes, **extra):
    return {"format_version": "1.2", "resource_changes": list(changes), **extra}


def logs(actions=("update",), before=None, after=None, **extra):
    base = {"name": "/x", "retention_in_days": 7}
    return change("aws_cloudwatch_log_group", list(actions), {**base, **(before or {})},
                  {**base, **(after or {})}, **extra)


class ClassifyTest(unittest.TestCase):
    def safe(self, *changes, **extra):
        return classify(plan(*changes, **extra))[0]

    def test_safe(self):
        self.assertTrue(self.safe())
        self.assertTrue(self.safe(logs(["no-op"]), logs(["read"])))
        self.assertTrue(self.safe(logs(after={"retention_in_days": 30})))
        self.assertTrue(self.safe(change("aws_cloudwatch_log_group", ["create"], None,
                                         {"name": "/y", "retention_in_days": 7}, {"arn": True, "id": True})))
        self.assertTrue(self.safe(change("aws_s3_bucket", ["create"], None, {"force_destroy": False},
                                         {"arn": True, "bucket": True, "tags_all": {}})))

    def test_destructive_actions_never_apply_alone(self):
        for actions in (["delete"], ["delete", "create"], ["create", "delete"], ["forget"], ["create", "forget"], []):
            self.assertFalse(self.safe(logs(actions)), actions)
        self.assertFalse(self.safe(logs(["no-op"], importing={"id": "x"})))
        self.assertFalse(self.safe(logs(importing={"id": "x"})))

    def test_sensitive_types_are_not_on_the_list(self):
        for kind in ("aws_iam_role", "aws_iam_role_policy", "aws_kms_key", "aws_security_group",
                     "aws_vpc_security_group_ingress_rule", "aws_route", "aws_subnet", "aws_vpc", "aws_vpc_endpoint",
                     "aws_s3_bucket_policy", "aws_s3_bucket_public_access_block", "aws_secretsmanager_secret",
                     "aws_secretsmanager_secret_version", "aws_eks_access_entry", "aws_eks_cluster",
                     "aws_iam_openid_connect_provider", "aws_db_instance", "aws_elasticache_replication_group",
                     "aws_s3_bucket_lifecycle_configuration", "aws_eks_addon", "something_new"):
            self.assertNotIn(kind, ALLOWED)
            for actions in (["create"], ["update"]):
                self.assertFalse(self.safe(change(kind, actions)), kind)
        self.assertFalse(self.safe(change("aws_s3_bucket", ["update"])))
        self.assertFalse(self.safe(change("aws_cloudwatch_log_group", ["create"], mode="data")))

    def test_one_unsafe_change_holds_the_whole_plan(self):
        self.assertFalse(self.safe(logs(), change("aws_iam_role", ["update"])))

    def test_unknown_values_drift_and_field_rules(self):
        self.assertFalse(self.safe(logs(unknown={"retention_in_days": True})))
        self.assertFalse(self.safe(logs(unknown={"kms_key_id": True})))
        self.assertFalse(self.safe(change("aws_cloudwatch_event_rule", ["create"], None, {},
                                          {"event_pattern": True})))
        self.assertFalse(self.safe(logs(after={"retention_in_days": 1})))
        self.assertFalse(self.safe(logs(before={"retention_in_days": 0})))
        self.assertFalse(self.safe(logs(after={"kms_key_id": "other"})))
        self.assertFalse(self.safe(change("aws_s3_bucket", ["create"], None, {"force_destroy": True})))
        drift = [{"address": "aws_cloudwatch_log_group.this"}]
        self.assertFalse(self.safe(logs(), resource_drift=drift))
        self.assertTrue(self.safe(logs(["no-op"]), resource_drift=drift))

    def test_incomplete_plans_are_unsafe(self):
        self.assertFalse(self.safe(errored=True))
        self.assertFalse(self.safe(complete=False))
        self.assertFalse(classify({})[0])

    def test_output_holds_no_values(self):
        secret = "hunter2-secret-value"
        _, lines = classify(plan(change("aws_secretsmanager_secret_version", ["update"],
                                        {"secret_string": secret}, {"secret_string": secret})))
        self.assertNotIn(secret, "\n".join(lines))
        self.assertIn("update aws_secretsmanager_secret_version", lines[0])


if __name__ == "__main__":
    unittest.main()
