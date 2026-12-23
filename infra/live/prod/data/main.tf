data "terraform_remote_state" "network" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "prod/network.tfstate"
    region = "us-east-1"
  }
}

data "terraform_remote_state" "cluster" {
  backend = "s3"
  config = {
    bucket = "rwp-tfstate-7k3q9d"
    key    = "prod/cluster.tfstate"
    region = "us-east-1"
  }
}

module "data" {
  source = "../../../modules/data"

  env                    = "prod"
  vpc_id                 = data.terraform_remote_state.network.outputs.vpc_id
  database_subnet_ids    = data.terraform_remote_state.network.outputs.database_subnet_ids
  node_security_group_id = data.terraform_remote_state.cluster.outputs.node_security_group_id
  db_instance_class      = "db.t4g.small"
  multi_az               = true
  backup_retention_days  = 14
  deletion_protection    = true
  cache_nodes            = 2
  secret_recovery_days   = 7
}
