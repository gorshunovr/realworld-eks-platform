# Survives every environment teardown.
resource "aws_route53_zone" "main" {
  #checkov:skip=CKV2_AWS_38:DNSSEC needs a DS record in a parent zone this code does not manage; listed as a known gap
  #checkov:skip=CKV2_AWS_39:query logs would cost money and nobody would read them
  name = var.domain
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_ecr_repository" "app" {
  #checkov:skip=CKV_AWS_136:encrypted with the AWS-managed key; a customer key adds cost and nothing we need
  for_each             = toset(["rwp/api", "rwp/frontend"])
  name                 = each.key
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  for_each   = aws_ecr_repository.app
  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the newest 1000 artifacts; signatures and SBOMs count too, and prod may run an old image"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 1000 }
      action       = { type = "expire" }
    }]
  })
}
