module "network" {
  source = "../../../modules/network"

  env                = "prod"
  cidr               = "10.20.0.0/16"
  single_nat_gateway = false
}
