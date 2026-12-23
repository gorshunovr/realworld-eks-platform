output "cluster_name" {
  value = module.eks.cluster_name
}

output "cluster_endpoint" {
  value = module.eks.cluster_endpoint
}

output "cluster_ca" {
  value = module.eks.cluster_certificate_authority_data
}

output "node_security_group_id" {
  value = module.eks.node_security_group_id
}

# The argocd layer publishes these as cluster secret annotations.
output "karpenter_node_role" {
  value = module.karpenter.node_iam_role_name
}

output "karpenter_queue" {
  value = module.karpenter.queue_name
}

output "loki_bucket" {
  value = aws_s3_bucket.this["loki"].bucket
}

output "backup_bucket" {
  value = aws_s3_bucket.this["backup"].bucket
}

output "incidents_bucket" {
  value = aws_s3_bucket.this["incidents"].bucket
}

output "certificate_arn" {
  value = aws_acm_certificate_validation.this.certificate_arn
}
