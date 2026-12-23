# The role of the jobs in agent.yml and incidents.yml that touch the incidents bucket: read
# evidence bundles, write agent traces and incident records, nothing else. Only a job in the
# GitHub environment "agent" of this repository may take it.
# The OIDC provider is made by infra/bootstrap.
data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

data "aws_iam_policy_document" "incident_reader_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:gorshunovr@34521622/realworld-eks-platform@1507938900:environment:agent"]
    }
  }
}

resource "aws_iam_role" "incident_reader" {
  name                 = "${local.name}-incident-reader"
  assume_role_policy   = data.aws_iam_policy_document.incident_reader_trust.json
  permissions_boundary = local.boundary
}

data "aws_iam_policy_document" "incident_reader" {
  statement {
    sid       = "ReadBundles"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.this["incidents"].arn}/bundles/*"]
  }
  statement {
    sid     = "WriteTracesAndRecords"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.this["incidents"].arn}/runs/*",
      "${aws_s3_bucket.this["incidents"].arn}/records/*",
    ]
  }
}

# The coding agent's job runs in the GitHub environment "coder". It can store its trace and
# nothing else: AWS refuses it the role above, so no code-writing run can read evidence.
data "aws_iam_policy_document" "trace_writer_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:gorshunovr@34521622/realworld-eks-platform@1507938900:environment:coder"]
    }
  }
}

resource "aws_iam_role" "trace_writer" {
  name                 = "${local.name}-trace-writer"
  assume_role_policy   = data.aws_iam_policy_document.trace_writer_trust.json
  permissions_boundary = local.boundary
}

data "aws_iam_policy_document" "trace_writer" {
  statement {
    sid       = "WriteTraces"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.this["incidents"].arn}/runs/*"]
  }
}

resource "aws_iam_role_policy" "trace_writer" {
  name   = "write-traces"
  role   = aws_iam_role.trace_writer.id
  policy = data.aws_iam_policy_document.trace_writer.json
}

resource "aws_iam_role_policy" "incident_reader" {
  name   = "read-incidents" # kept, so the policy is updated in place
  role   = aws_iam_role.incident_reader.id
  policy = data.aws_iam_policy_document.incident_reader.json
}
