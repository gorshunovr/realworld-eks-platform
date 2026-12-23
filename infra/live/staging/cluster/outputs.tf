output "cluster_name" {
  value = module.cluster.cluster_name
}

output "cluster_endpoint" {
  value = module.cluster.cluster_endpoint
}

output "cluster_ca" {
  value = module.cluster.cluster_ca
}

output "node_security_group_id" {
  value = module.cluster.node_security_group_id
}

output "karpenter_node_role" {
  value = module.cluster.karpenter_node_role
}

output "karpenter_queue" {
  value = module.cluster.karpenter_queue
}

output "loki_bucket" {
  value = module.cluster.loki_bucket
}

output "backup_bucket" {
  value = module.cluster.backup_bucket
}

output "incidents_bucket" {
  value = module.cluster.incidents_bucket
}

output "certificate_arn" {
  value = module.cluster.certificate_arn
}
