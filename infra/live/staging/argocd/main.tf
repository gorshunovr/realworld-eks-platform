data "terraform_remote_state" "network" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "staging/network.tfstate"
    region = "us-east-1"
  }
}

data "terraform_remote_state" "cluster" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "staging/cluster.tfstate"
    region = "us-east-1"
  }
}

data "terraform_remote_state" "data" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "staging/data.tfstate"
    region = "us-east-1"
  }
}

module "argocd" {
  source = "../../../modules/argocd"

  env                  = "staging"
  region               = "us-east-1"
  ha                   = false
  vpc_id               = data.terraform_remote_state.network.outputs.vpc_id
  cluster_name         = data.terraform_remote_state.cluster.outputs.cluster_name
  domain               = var.domain
  host                 = "staging.${var.domain}"
  loki_bucket          = data.terraform_remote_state.cluster.outputs.loki_bucket
  backup_bucket        = data.terraform_remote_state.cluster.outputs.backup_bucket
  incidents_bucket     = data.terraform_remote_state.cluster.outputs.incidents_bucket
  karpenter_node_role  = data.terraform_remote_state.cluster.outputs.karpenter_node_role
  karpenter_queue      = data.terraform_remote_state.cluster.outputs.karpenter_queue
  db_master_secret_arn = data.terraform_remote_state.data.outputs.db_master_secret_arn
}
