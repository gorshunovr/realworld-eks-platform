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

module "data" {
  source = "../../../modules/data"

  env                    = "staging"
  vpc_id                 = data.terraform_remote_state.network.outputs.vpc_id
  database_subnet_ids    = data.terraform_remote_state.network.outputs.database_subnet_ids
  node_security_group_id = data.terraform_remote_state.cluster.outputs.node_security_group_id
  db_instance_class      = "db.t4g.micro"
  multi_az               = false
  backup_retention_days  = 7
  deletion_protection    = false
  cache_nodes            = 1
  secret_recovery_days   = 0
}
