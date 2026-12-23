variable "env" {
  type = string
}

variable "region" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "cluster_name" {
  type = string
}

variable "domain" {
  type = string
}

variable "host" {
  type = string
}

variable "loki_bucket" {
  type = string
}

variable "backup_bucket" {
  type = string
}

variable "incidents_bucket" {
  type = string
}

variable "karpenter_node_role" {
  type = string
}

variable "karpenter_queue" {
  type = string
}

variable "db_master_secret_arn" {
  type = string
}

variable "ha" {
  type        = bool
  description = "Redis HA and two replicas of the stateless parts; needs 3 nodes"
}
