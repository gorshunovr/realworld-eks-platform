locals {
  name     = "rwp-${var.env}"
  boundary = data.aws_iam_policy.boundary.arn

  iam_arn    = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}"
  admin_arns = { for r in var.admin_role_names : r => "${local.iam_arn}:role/${r}" }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_default_tags" "current" {}

data "aws_iam_policy" "boundary" {
  name = "rwp-boundary"
}

module "eks" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.31.0"

  name               = local.name
  kubernetes_version = "1.36"
  vpc_id             = var.vpc_id
  subnet_ids         = var.private_subnet_ids
  # Tags instances and volumes, which provider default_tags don't reach.
  tags = data.aws_default_tags.current.tags

  endpoint_private_access      = true
  endpoint_public_access       = true
  endpoint_public_access_cidrs = var.operator_cidrs

  # Access entries only; no aws-auth ConfigMap, no implicit creator admin.
  authentication_mode                      = "API"
  enable_cluster_creator_admin_permissions = false
  access_entries = {
    for name, arn in local.admin_arns : name => {
      principal_arn = arn
      policy_associations = {
        admin = {
          policy_arn   = "arn:${data.aws_partition.current.partition}:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
          access_scope = { type = "cluster" }
        }
      }
    }
  }

  # Envelope encryption of Kubernetes secrets with a key of our own. Fixed
  # administrators, so the key policy doesn't change with whoever applies.
  encryption_config               = { resources = ["secrets"] }
  kms_key_administrators          = values(local.admin_arns)
  kms_key_deletion_window_in_days = 7

  enabled_log_types                      = ["api", "audit", "authenticator", "controllerManager", "scheduler"]
  cloudwatch_log_group_retention_in_days = 7

  # Pods use Pod Identity, so no IRSA OIDC provider.
  enable_irsa = false

  iam_role_name                     = "${local.name}-cluster"
  iam_role_use_name_prefix          = false
  iam_role_permissions_boundary     = local.boundary
  encryption_policy_name            = "${local.name}-cluster-encryption"
  encryption_policy_use_name_prefix = false

  node_security_group_tags = {
    "karpenter.sh/discovery" = local.name
  }

  # most_recent = false takes EKS's default version for 1.36.
  addons = {
    vpc-cni = {
      most_recent                 = false
      before_compute              = true
      resolve_conflicts_on_create = "OVERWRITE"
      configuration_values = jsonencode({
        enableNetworkPolicy = "true"
        env = {
          ENABLE_PREFIX_DELEGATION = "true"
          WARM_PREFIX_TARGET       = "1"
        }
      })
    }
    eks-pod-identity-agent = {
      most_recent    = false
      before_compute = true
    }
    kube-proxy     = { most_recent = false }
    coredns        = { most_recent = false }
    metrics-server = { most_recent = false }
    aws-ebs-csi-driver = {
      most_recent = false
      pod_identity_association = [{
        role_arn        = module.ebs_csi_identity.iam_role_arn
        service_account = "ebs-csi-controller-sa"
      }]
    }
  }

  eks_managed_node_groups = {
    default = {
      name           = "${local.name}-default"
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = ["t3a.medium"] # the organization policy allows t2, t3 and t3a up to medium
      min_size       = var.node_count
      desired_size   = var.node_count
      max_size       = var.node_count + 1

      iam_role_name                 = "${local.name}-node"
      iam_role_use_name_prefix      = false
      iam_role_permissions_boundary = local.boundary

      # IMDSv2 only, and one hop so pods can't reach the node's credentials.
      metadata_options = {
        http_endpoint               = "enabled"
        http_tokens                 = "required"
        http_put_response_hop_limit = 1
      }

      block_device_mappings = {
        root = {
          device_name = "/dev/xvda"
          ebs = {
            volume_type           = "gp3"
            volume_size           = 50
            encrypted             = true
            delete_on_termination = true
          }
        }
      }

      # With prefix delegation the ENI-based pod limit no longer applies.
      cloudinit_pre_nodeadm = [{
        content_type = "application/node.eks.aws"
        content      = <<-EOT
          apiVersion: node.eks.aws/v1alpha1
          kind: NodeConfig
          spec:
            kubelet:
              config:
                maxPods: 40
        EOT
      }]
    }
  }
}

# Controller role, node role, interruption queue and the Pod Identity
# association for kube-system/karpenter.
module "karpenter" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/eks/aws//modules/karpenter"
  version = "~> 21.31.0"

  cluster_name = module.eks.cluster_name

  iam_role_name                     = "${local.name}-karpenter"
  iam_role_use_name_prefix          = false
  iam_role_permissions_boundary_arn = local.boundary
  iam_policy_name                   = "${local.name}-karpenter"
  iam_policy_use_name_prefix        = false
  # The policy is close to the 6144 character limit of a managed policy.
  enable_inline_policy = true

  node_iam_role_name                 = "${local.name}-karpenter-node"
  node_iam_role_use_name_prefix      = false
  node_iam_role_permissions_boundary = local.boundary

  queue_name       = "${local.name}-karpenter"
  rule_name_prefix = "${local.name}-"
}
