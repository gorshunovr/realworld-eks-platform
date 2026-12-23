variable "env" {
  type        = string
  description = "staging or prod"
}

variable "vpc_id" {
  type = string
}

variable "private_subnet_ids" {
  type = list(string)
}

variable "operator_cidrs" {
  type        = list(string)
  description = "Who may reach the public EKS API endpoint. Passed at run time, never committed."
  validation {
    condition     = length(var.operator_cidrs) > 0 && !contains(var.operator_cidrs, "0.0.0.0/0")
    error_message = "operator_cidrs must list at least one CIDR and not 0.0.0.0/0."
  }
}

variable "domain" {
  type        = string
  description = "Route 53 zone that external-dns may change"
}

variable "host" {
  type        = string
  description = "Public hostname of this environment, for the certificate"
}

variable "node_count" {
  type        = number
  description = "Nodes in the managed node group; Karpenter adds the rest"
}

variable "admin_role_names" {
  type        = list(string)
  description = "IAM roles that get cluster admin"
  default     = ["rwp-deployer"]
}

variable "force_destroy_buckets" {
  type        = bool
  description = "Delete buckets with their objects on destroy"
}

variable "log_retention_days" {
  type        = number
  description = "Loki objects expire after this"
}

variable "backup_retention_days" {
  type        = number
  description = "Backup objects expire after this"
}
