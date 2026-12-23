locals {
  account = data.aws_caller_identity.current.account_id
  iam     = "arn:${data.aws_partition.current.partition}:iam::${local.account}"
  # The deployer may manage IAM only under these names. Bootstrap roles
  # (rwp-ci-*, rwp-deployer) and Control Tower roles are out of its reach.
  env_iam = flatten([for e in ["staging", "prod"] : [
    for t in ["role", "policy", "instance-profile"] : "${local.iam}:${t}/rwp-${e}-*"
  ]])
}

# ---------- Boundary: the most any role created by the deployer can ever do
data "aws_iam_policy_document" "boundary" {
  #checkov:skip=CKV_AWS_1:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_49:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_107:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_108:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_109:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_110:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_111:a boundary grants nothing; it is a ceiling that starts from everything and denies
  #checkov:skip=CKV_AWS_356:a boundary grants nothing; it is a ceiling that starts from everything and denies
  statement {
    sid       = "Ceiling"
    actions   = ["*"]
    resources = ["*"]
  }
  statement {
    sid    = "NoIdentityChanges"
    effect = "Deny"
    actions = [
      "iam:CreateUser", "iam:CreateRole", "iam:CreatePolicy*", "iam:CreateAccessKey", "iam:CreateLoginProfile",
      "iam:Put*", "iam:Attach*", "iam:Detach*", "iam:Update*", "iam:DeleteRole*", "iam:DeletePolicy*",
      "iam:SetDefaultPolicyVersion", "organizations:*", "account:*",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "NoStateOrRoleHopping"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
  }
  statement {
    sid       = "NoAssumingBootstrapRoles"
    effect    = "Deny"
    actions   = ["sts:AssumeRole"]
    resources = ["${local.iam}:role/rwp-deployer", "${local.iam}:role/rwp-ci-*", "${local.iam}:role/aws-*", "${local.iam}:role/AWS*"]
  }
}

resource "aws_iam_policy" "boundary" {
  name   = "rwp-boundary"
  policy = data.aws_iam_policy_document.boundary.json
}

# ---------- Deployer: PowerUser plus IAM limited to environment-named objects
data "aws_iam_policy_document" "deployer_iam" {
  #checkov:skip=CKV_AWS_356:only IAM Get and List use "*"; every write is limited to environment names
  statement {
    sid       = "ReadIam"
    actions   = ["iam:Get*", "iam:List*"]
    resources = ["*"]
  }
  statement {
    sid       = "GrantOnlyInsideBoundary"
    actions   = ["iam:CreateRole", "iam:PutRolePolicy", "iam:AttachRolePolicy", "iam:PutRolePermissionsBoundary"]
    resources = local.env_iam
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.boundary.arn]
    }
  }
  statement {
    sid = "ManageEnvironmentIam"
    actions = [
      "iam:DeleteRole", "iam:DeleteRolePolicy", "iam:DetachRolePolicy", "iam:UpdateRole", "iam:UpdateRoleDescription",
      "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:PassRole",
      "iam:CreatePolicy", "iam:DeletePolicy", "iam:CreatePolicyVersion", "iam:DeletePolicyVersion", "iam:TagPolicy", "iam:UntagPolicy",
      "iam:CreateInstanceProfile", "iam:DeleteInstanceProfile", "iam:AddRoleToInstanceProfile",
      "iam:RemoveRoleFromInstanceProfile", "iam:TagInstanceProfile", "iam:UntagInstanceProfile",
    ]
    resources = local.env_iam
  }
  statement {
    sid       = "EksOidcProviders"
    actions   = ["iam:CreateOpenIDConnectProvider", "iam:DeleteOpenIDConnectProvider", "iam:TagOpenIDConnectProvider", "iam:UntagOpenIDConnectProvider", "iam:UpdateOpenIDConnectProviderThumbprint"]
    resources = ["${local.iam}:oidc-provider/oidc.eks.us-east-1.amazonaws.com/*"]
  }
}

resource "aws_iam_policy" "deployer_iam" {
  name   = "rwp-deployer-iam"
  policy = data.aws_iam_policy_document.deployer_iam.json
}

data "aws_iam_policy_document" "deployer_trust" {
  statement {
    sid     = "OperatorWithMfa"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = [aws_iam_user.operator.arn]
    }
    condition {
      test     = "Bool"
      variable = "aws:MultiFactorAuthPresent"
      values   = ["true"]
    }
  }
}

resource "aws_iam_role" "deployer" {
  name                 = "rwp-deployer"
  description          = "Terraform from the operator's laptop"
  assume_role_policy   = data.aws_iam_policy_document.deployer_trust.json
  max_session_duration = 14400
}

# ---------- Operator: a person who can do nothing except become the deployer
resource "aws_iam_user" "operator" {
  #checkov:skip=CKV_AWS_273:single sign-on belongs to the parent organization; this user has no access key
  name = "rwp-operator"
}

data "aws_iam_policy_document" "operator" {
  statement {
    sid       = "BecomeDeployer"
    actions   = ["sts:AssumeRole"]
    resources = ["${local.iam}:role/rwp-deployer"]
  }
  statement {
    sid = "OwnPasswordAndMfa"
    actions = [
      "iam:GetUser", "iam:ChangePassword", "iam:ListMFADevices", "iam:EnableMFADevice", "iam:ResyncMFADevice",
      "iam:CreateVirtualMFADevice",
    ]
    resources = ["${local.iam}:user/$${aws:username}", "${local.iam}:mfa/*"]
  }
  statement {
    sid       = "ListForConsole"
    actions   = ["iam:GetAccountPasswordPolicy", "iam:ListVirtualMFADevices"]
    resources = ["*"]
  }
}

resource "aws_iam_user_policy" "operator" {
  #checkov:skip=CKV_AWS_40:One operator; a group would add nothing
  name   = "rwp-operator"
  user   = aws_iam_user.operator.name
  policy = data.aws_iam_policy_document.operator.json
}

resource "aws_iam_user_policy_attachment" "operator_cli_login" {
  #checkov:skip=CKV_AWS_40:one operator; a group would add nothing
  user       = aws_iam_user.operator.name
  policy_arn = "arn:aws:iam::aws:policy/SignInLocalDevelopmentAccess"
}

# ---------- GitHub Actions: three roles, none usable from another repo or fork
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  ci_roles = {
    # any workflow on main: push images
    push = ["ref:refs/heads/main"]
    # pull requests from this repo and main: read-only plan
    plan = ["pull_request", "ref:refs/heads/main"]
    # only jobs in protected GitHub environments: apply
    apply = ["environment:infra-staging", "environment:infra-prod"]
  }
}

data "aws_iam_policy_document" "ci_trust" {
  for_each = local.ci_roles
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [for p in setproduct(var.github_subjects, each.value) : "${p[0]}:${p[1]}"]
    }
  }
}

resource "aws_iam_role" "ci" {
  for_each             = local.ci_roles
  name                 = "rwp-ci-${each.key}"
  assume_role_policy   = data.aws_iam_policy_document.ci_trust[each.key].json
  max_session_duration = each.key == "apply" ? 7200 : 3600
}

data "aws_iam_policy_document" "ci_push" {
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    actions = [
      "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:DescribeImages",
      "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage",
    ]
    resources = [for r in aws_ecr_repository.app : r.arn]
  }
}

resource "aws_iam_role_policy" "ci_push" {
  name   = "ecr-push"
  role   = aws_iam_role.ci["push"].id
  policy = data.aws_iam_policy_document.ci_push.json
}

resource "aws_iam_role_policy_attachment" "ci_plan" {
  role       = aws_iam_role.ci["plan"].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy_attachment" "admin_power" {
  for_each   = { deployer = aws_iam_role.deployer.name, ci = aws_iam_role.ci["apply"].name }
  role       = each.value
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess"
}

resource "aws_iam_role_policy_attachment" "admin_iam" {
  for_each   = { deployer = aws_iam_role.deployer.name, ci = aws_iam_role.ci["apply"].name }
  role       = each.value
  policy_arn = aws_iam_policy.deployer_iam.arn
}
