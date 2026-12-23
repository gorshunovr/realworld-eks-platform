locals {
  ci_plan_may_read = { incidents = "index/*", backup = "ops/*" }

  # expire: key prefix => days; "" is the whole bucket
  buckets = {
    loki   = { expire = { "" = var.log_retention_days } }
    backup = { expire = { "" = var.backup_retention_days } }
    # bundles/ redacted evidence, index/ names and alert state (for incidents.yml),
    # runs/ agent traces, records/ incident records
    incidents = { expire = { "bundles/" = 30, "index/" = 30, "runs/" = 90, "records/" = 365 } }
  }
}

resource "random_id" "bucket" {
  for_each    = local.buckets
  byte_length = 4
}

resource "aws_s3_bucket" "this" {
  #checkov:skip=CKV_AWS_18:No access-log bucket; object access is limited to one pod role
  #checkov:skip=CKV_AWS_144:One region only; the organization policy blocks the others
  #checkov:skip=CKV2_AWS_62:Nothing consumes bucket events
  for_each      = local.buckets
  bucket        = "${local.name}-${each.key}-${random_id.bucket[each.key].hex}"
  force_destroy = var.force_destroy_buckets
}

resource "aws_s3_bucket_versioning" "this" {
  for_each = local.buckets
  bucket   = aws_s3_bucket.this[each.key].id
  versioning_configuration {
    status = "Enabled"
  }
}

# AWS-managed KMS key, like the state bucket: the pods need no key permissions.
resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = local.buckets
  bucket   = aws_s3_bucket.this[each.key].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each                = local.buckets
  bucket                  = aws_s3_bucket.this[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "bucket" {
  for_each = local.buckets
  statement {
    sid       = "DenyPlaintext"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.this[each.key].arn, "${aws_s3_bucket.this[each.key].arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
  # Pull requests can use this role. It may read settings, never dumps, logs or evidence.
  # In the incidents bucket it may read the index objects, which hold no evidence, and in
  # the backup bucket the reports of database operations: keys, times and row counts.
  statement {
    sid           = "DenyDataToCiPlan"
    effect        = "Deny"
    actions       = ["s3:GetObject*"]
    resources     = contains(keys(local.ci_plan_may_read), each.key) ? null : ["${aws_s3_bucket.this[each.key].arn}/*"]
    not_resources = contains(keys(local.ci_plan_may_read), each.key) ? [aws_s3_bucket.this[each.key].arn, "${aws_s3_bucket.this[each.key].arn}/${local.ci_plan_may_read[each.key]}"] : null
    principals {
      type        = "AWS"
      identifiers = ["${local.iam_arn}:role/rwp-ci-plan"]
    }
  }
}

resource "aws_s3_bucket_policy" "this" {
  for_each   = local.buckets
  bucket     = aws_s3_bucket.this[each.key].id
  policy     = data.aws_iam_policy_document.bucket[each.key].json
  depends_on = [aws_s3_bucket_public_access_block.this]
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  for_each = local.buckets
  bucket   = aws_s3_bucket.this[each.key].id
  rule {
    id     = "abort-uploads"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
  dynamic "rule" {
    for_each = each.value.expire
    content {
      id     = rule.key == "" ? "expire" : "expire-${trimsuffix(rule.key, "/")}"
      status = "Enabled"
      filter {
        prefix = rule.key
      }
      expiration {
        days = rule.value
      }
      noncurrent_version_expiration {
        noncurrent_days = 7
      }
    }
  }
  depends_on = [aws_s3_bucket_versioning.this]
}
