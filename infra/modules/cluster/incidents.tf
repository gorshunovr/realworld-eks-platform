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

resource "aws_iam_role_policy" "incident_reader" {
  name   = "read-incidents" # kept, so the policy is updated in place
  role   = aws_iam_role.incident_reader.id
  policy = data.aws_iam_policy_document.incident_reader.json
}
