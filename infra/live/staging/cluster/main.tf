data "terraform_remote_state" "network" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "staging/network.tfstate"
    region = "us-east-1"
  }
}

module "cluster" {
  source = "../../../modules/cluster"

  env                   = "staging"
  vpc_id                = data.terraform_remote_state.network.outputs.vpc_id
  private_subnet_ids    = data.terraform_remote_state.network.outputs.private_subnet_ids
  operator_cidrs        = var.operator_cidrs
  domain                = var.domain
  host                  = "staging.${var.domain}"
  node_count            = 3
  force_destroy_buckets = true
  # GitHub builds and removes staging (.github/workflows/staging.yml). Never add this to prod.
  admin_role_names      = ["rwp-deployer", "rwp-ci-staging"]
  log_retention_days    = 7
  backup_retention_days = 7
}
