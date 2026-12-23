locals {
  name = "rwp-${var.env}"
  azs  = ["us-east-1a", "us-east-1b", "us-east-1c"]
}

data "aws_region" "current" {}

# The deployer can only create roles that carry this boundary.
data "aws_iam_policy" "boundary" {
  name = "rwp-boundary"
}

module "vpc" {
  #checkov:skip=CKV_TF_1:Registry module pinned to a minor version
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.9.0"

  name = local.name
  cidr = var.cidr
  azs  = local.azs

  private_subnets  = [for i in range(3) : cidrsubnet(var.cidr, 3, i)]
  public_subnets   = [for i in range(3) : cidrsubnet(var.cidr, 6, 24 + i)]
  database_subnets = [for i in range(3) : cidrsubnet(var.cidr, 8, 112 + i)]

  # Own route table with neither NAT nor internet gateway. The data layer
  # creates the subnet group.
  create_database_subnet_route_table = true
  create_database_subnet_group       = false

  enable_nat_gateway     = true
  single_nat_gateway     = var.single_nat_gateway
  one_nat_gateway_per_az = !var.single_nat_gateway

  public_subnet_tags = {
    "kubernetes.io/role/elb" = "1"
  }
  private_subnet_tags = {
    "kubernetes.io/role/internal-elb" = "1"
    "karpenter.sh/discovery"          = local.name
  }

  enable_flow_log                                 = true
  create_flow_log_cloudwatch_log_group            = true
  create_flow_log_cloudwatch_iam_role             = true
  flow_log_cloudwatch_log_group_retention_in_days = 7
  vpc_flow_log_iam_role_name                      = "${local.name}-flow-logs"
  vpc_flow_log_iam_role_use_name_prefix           = false
  vpc_flow_log_iam_policy_name                    = "${local.name}-flow-logs"
  vpc_flow_log_iam_policy_use_name_prefix         = false
  vpc_flow_log_permissions_boundary               = data.aws_iam_policy.boundary.arn
}

# Gateway endpoint: free, and keeps S3 traffic (image layers, Loki) off the NAT.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = module.vpc.vpc_id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = module.vpc.private_route_table_ids
  tags              = { Name = "${local.name}-s3" }
}
