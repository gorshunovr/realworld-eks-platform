variable "env" {
  type        = string
  description = "staging or prod"
}

variable "vpc_id" {
  type = string
}

variable "database_subnet_ids" {
  type = list(string)
}

variable "node_security_group_id" {
  type = string
}

variable "db_instance_class" {
  type = string
}

variable "multi_az" {
  type = bool
}

variable "backup_retention_days" {
  type        = number
  description = "Automated backups and point-in-time recovery window"
}

variable "deletion_protection" {
  type = bool
}

variable "cache_nodes" {
  type        = number
  description = "1, or 2 and more for a replica with automatic failover"
}

variable "secret_recovery_days" {
  type        = number
  description = "0 deletes secrets at once, so a rebuild can reuse the names"
}

variable "secret_version" {
  type        = number
  description = "Raise to generate and write new passwords"
  default     = 1
}
