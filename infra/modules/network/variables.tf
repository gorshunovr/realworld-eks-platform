variable "env" {
  type        = string
  description = "staging or prod"
}

variable "cidr" {
  type        = string
  description = "VPC CIDR, a /16"
}

variable "single_nat_gateway" {
  type        = bool
  description = "One shared NAT gateway instead of one per zone"
}
