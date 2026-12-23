module "network" {
  source = "../../../modules/network"

  env                = "staging"
  cidr               = "10.10.0.0/16"
  single_nat_gateway = true
}
