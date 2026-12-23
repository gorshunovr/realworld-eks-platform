# Daily EBS snapshots of the volumes that hold data only Kubernetes knows about
# (Prometheus). The StorageClass gp3-snapshot (gitops/platform/config) puts the tag
# on the volume. The organization policy blocks AWS Backup, so Data Lifecycle Manager.
data "aws_iam_policy_document" "dlm_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["dlm.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dlm" {
  name                 = "${local.name}-dlm"
  assume_role_policy   = data.aws_iam_policy_document.dlm_trust.json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy_attachment" "dlm" {
  role       = aws_iam_role.dlm.name
  policy_arn = "${local.arn_prefix}:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

resource "aws_dlm_lifecycle_policy" "volumes" {
  description        = "${local.name} daily volume snapshots"
  execution_role_arn = aws_iam_role.dlm.arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]
    target_tags    = { "rwp-snapshot" = local.name }

    schedule {
      name      = "daily"
      copy_tags = true
      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["03:30"]
      }
      retain_rule {
        count = 7
      }
      tags_to_add = { SnapshotCreator = "dlm" }
    }
  }

  depends_on = [aws_iam_role_policy_attachment.dlm]
}
