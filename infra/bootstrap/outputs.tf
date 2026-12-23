output "name_servers" {
  value = aws_route53_zone.main.name_servers
}
output "zone_id" {
  value = aws_route53_zone.main.zone_id
}
output "ecr_urls" {
  value = { for k, r in aws_ecr_repository.app : k => r.repository_url }
}
output "ci_role_arns" {
  value = { for k, r in aws_iam_role.ci : k => r.arn }
}
output "deployer_role_arn" {
  value = aws_iam_role.deployer.arn
}
output "boundary_arn" {
  value = aws_iam_policy.boundary.arn
}
