# Pod Identity roles from the contract. Karpenter's is in main.tf.

data "aws_route53_zone" "main" {
  name = var.domain
}

data "aws_region" "current" {}

locals {
  arn_prefix     = "arn:${data.aws_partition.current.partition}"
  regional_scope = "${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}"

  # Roles whose policy is written here: suffix => namespace, service account, statements.
  custom_identities = {
    external-secrets = {
      namespace       = "external-secrets"
      service_account = "external-secrets"
      statements = [
        {
          sid       = "EnvironmentSecrets"
          actions   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
          resources = ["${local.arn_prefix}:secretsmanager:${local.regional_scope}:secret:rwp/${var.env}/*"]
          condition = null
        },
        {
          # RDS names this secret itself; its tag says which instance owns it.
          sid       = "RdsMasterSecret"
          actions   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
          resources = ["${local.arn_prefix}:secretsmanager:${local.regional_scope}:secret:rds!db-*"]
          condition = [{
            test     = "StringEquals"
            variable = "secretsmanager:ResourceTag/aws:rds:primaryDBInstanceArn"
            values   = ["${local.arn_prefix}:rds:${local.regional_scope}:db:${local.name}-db"]
          }]
        },
      ]
    }
    kyverno = {
      namespace       = "kyverno"
      service_account = "kyverno-admission-controller"
      statements = [
        {
          sid       = "RegistryLogin"
          actions   = ["ecr:GetAuthorizationToken"]
          resources = ["*"]
          condition = null
        },
        {
          # Reads image signatures to verify them.
          sid       = "ReadImages"
          actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
          resources = ["${local.arn_prefix}:ecr:${local.regional_scope}:repository/rwp/*"]
          condition = null
        },
      ]
    }
    loki = {
      namespace       = "monitoring"
      service_account = "loki"
      statements = [
        {
          sid       = "List"
          actions   = ["s3:ListBucket"]
          resources = [aws_s3_bucket.this["loki"].arn]
          condition = null
        },
        {
          sid       = "Objects"
          actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
          resources = ["${aws_s3_bucket.this["loki"].arn}/*"]
          condition = null
        },
      ]
    }
    alert-bridge = {
      namespace       = "monitoring"
      service_account = "alert-bridge"
      statements = [
        {
          sid       = "WriteBundles"
          actions   = ["s3:PutObject"]
          resources = ["${aws_s3_bucket.this["incidents"].arn}/*"]
          condition = null
        },
      ]
    }
    db-backup = {
      namespace       = "app"
      service_account = "db-backup"
      statements = [
        {
          sid       = "WriteBackups"
          actions   = ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
          resources = ["${aws_s3_bucket.this["backup"].arn}/*"]
          condition = null
        },
      ]
    }
    # Only the restore Job that the owner asked for uses this account.
    db-restore = {
      namespace       = "app"
      service_account = "db-restore"
      statements = [
        {
          sid       = "ListDumps"
          actions   = ["s3:ListBucket"]
          resources = [aws_s3_bucket.this["backup"].arn]
          condition = null
        },
        {
          sid     = "ReadDumps"
          actions = ["s3:GetObject"]
          resources = [
            "${aws_s3_bucket.this["backup"].arn}/postgres/*",
            "${aws_s3_bucket.this["backup"].arn}/pre-restore/*",
          ]
          condition = null
        },
        {
          sid     = "WriteSafetyDumpAndReport"
          actions = ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
          resources = [
            "${aws_s3_bucket.this["backup"].arn}/pre-restore/*",
            "${aws_s3_bucket.this["backup"].arn}/ops/*",
          ]
          condition = null
        },
      ]
    }
    grafana = {
      namespace       = "monitoring"
      service_account = "grafana"
      statements = [
        {
          sid = "ReadCloudWatch"
          actions = [
            "cloudwatch:DescribeAlarms", "cloudwatch:DescribeAlarmsForMetric", "cloudwatch:DescribeAlarmHistory",
            "cloudwatch:ListMetrics", "cloudwatch:GetMetricData", "cloudwatch:GetInsightRuleReport",
            "logs:DescribeLogGroups", "logs:GetLogGroupFields", "logs:StartQuery", "logs:StopQuery",
            "logs:GetQueryResults", "logs:GetLogEvents",
            "ec2:DescribeTags", "ec2:DescribeInstances", "ec2:DescribeRegions", "tag:GetResources",
          ]
          resources = ["*"]
          condition = null
        },
      ]
    }
  }
}

module "custom_identity" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source   = "terraform-aws-modules/eks-pod-identity/aws"
  version  = "~> 2.12.0"
  for_each = local.custom_identities

  name                     = "${local.name}-${each.key}"
  use_name_prefix          = false
  permissions_boundary_arn = local.boundary

  attach_custom_policy = true
  policy_statements    = each.value.statements

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = each.value.namespace
      service_account = each.value.service_account
    }
  }
}

module "lbc_identity" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12.0"

  name                     = "${local.name}-lbc"
  use_name_prefix          = false
  permissions_boundary_arn = local.boundary

  attach_aws_lb_controller_policy = true
  aws_lb_controller_policy_name   = "${local.name}-lbc"

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "kube-system"
      service_account = "aws-load-balancer-controller"
    }
  }
}

module "external_dns_identity" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12.0"

  name                     = "${local.name}-external-dns"
  use_name_prefix          = false
  permissions_boundary_arn = local.boundary

  attach_external_dns_policy    = true
  external_dns_policy_name      = "${local.name}-external-dns"
  external_dns_hosted_zone_arns = [data.aws_route53_zone.main.arn]

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "external-dns"
      service_account = "external-dns"
    }
  }
}

# No association here: the add-on creates it, so it exists before the pods do.
module "ebs_csi_identity" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12.0"

  name                     = "${local.name}-ebs-csi"
  use_name_prefix          = false
  permissions_boundary_arn = local.boundary

  additional_policy_arns = {
    ebs = "${local.arn_prefix}:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
  }
}
