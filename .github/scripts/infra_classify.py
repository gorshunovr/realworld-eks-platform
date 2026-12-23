#!/usr/bin/env python3
"""May this Terraform plan apply itself?

    terraform show -json PLAN | python3 -I -B .github/scripts/infra_classify.py

Prints one line per change (action, type, address; never a value) and ends with SAFE or
UNSAFE. Exit code 0 is SAFE, 10 is UNSAFE, anything else is a failure. Deny by default:
a change is safe only if its type is in ALLOWED and every rule below agrees.
"""
import json
import sys

# type: (actions that may apply alone, fields whose new value must be known)
# Short on purpose. Before adding a type, ask: can a change to it delete data, open access,
# change who may do what, or move traffic? If so, it does not belong here.
ALLOWED = {
    "aws_cloudwatch_log_group": (("create", "update"), ("name", "retention_in_days")),
    "aws_cloudwatch_metric_alarm": (("create", "update"), ("alarm_name", "threshold")),
    "aws_cloudwatch_dashboard": (("create", "update"), ("dashboard_name", "dashboard_body")),
    "aws_cloudwatch_event_rule": (("create", "update"), ("event_pattern", "schedule_expression")),
    "aws_s3_bucket": (("create",), ("bucket_prefix", "force_destroy")),
    "aws_sqs_queue": (("create",), ("name",)),
}
# Computed values that may be unknown when something is only updated.
COMPUTED = ("arn", "id", "tags_all")


def unknown(value):
    """True if anything inside an after_unknown value is unknown."""
    if isinstance(value, dict):
        return any(unknown(v) for v in value.values())
    if isinstance(value, list):
        return any(unknown(v) for v in value)
    return value is True


def why_unsafe(resource, drifted):
    """None if this one change may apply alone, else the reason."""
    change = resource.get("change") or {}
    actions = change.get("actions")
    if change.get("importing"):
        return "it imports"
    if actions not in (["create"], ["update"]):
        return "only create and in-place update apply alone"
    action, kind = actions[0], resource.get("type")
    if resource.get("mode") != "managed" or kind not in ALLOWED:
        return "the type is not on the allow-list"
    allowed, fields = ALLOWED[kind]
    if action not in allowed:
        return f"{action} of this type needs approval"
    if resource.get("address") in drifted:
        return "it would revert a change made outside Terraform"
    after_unknown = change.get("after_unknown") or {}
    before, after = change.get("before") or {}, change.get("after") or {}
    if any(unknown(after_unknown.get(field)) for field in fields):
        return "a value that matters is not known yet"
    if action == "update":
        if any(unknown(v) for k, v in after_unknown.items() if k not in COMPUTED):
            return "a value that matters is not known yet"
        if before.get("kms_key_id") != after.get("kms_key_id"):
            return "it changes the encryption key"
        if kind == "aws_cloudwatch_log_group":
            old, new = before.get("retention_in_days") or 0, after.get("retention_in_days") or 0
            if new and (not old or new < old):  # 0 keeps for ever
                return "it shortens the retention, which deletes logs"
    elif after.get("force_destroy"):
        return "force_destroy"
    return None


def classify(plan):
    """(safe, lines). Lines hold the action, type and address, nothing from inside a resource."""
    drifted = {r.get("address") for r in plan.get("resource_drift") or []}
    safe, lines = True, []
    for resource in plan.get("resource_changes") or []:
        change = resource.get("change") or {}
        actions = change.get("actions") or []
        if actions in (["no-op"], ["read"]) and not change.get("importing"):
            continue
        reason = why_unsafe(resource, drifted)
        safe = safe and not reason
        lines.append(f"{'+'.join(actions) or '?'} {resource.get('type')} {resource.get('address')}"
                     + (f"  (needs approval: {reason})" if reason else ""))
    if plan.get("errored") or plan.get("complete") is False or plan.get("deferred_changes"):
        safe = False
        lines.append("the plan is incomplete  (needs approval)")
    if "format_version" not in plan:
        safe = False
        lines.append("this is not a plan  (needs approval)")
    return safe, sorted(lines)


if __name__ == "__main__":
    ok, out = classify(json.load(sys.stdin))
    print("\n".join(out + ["SAFE" if ok else "UNSAFE"]))
    sys.exit(0 if ok else 10)
