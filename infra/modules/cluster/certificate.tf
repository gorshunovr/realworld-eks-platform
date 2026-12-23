# One certificate per environment for the app and Grafana. The load balancer
# controller picks it up by hostname.
resource "aws_acm_certificate" "this" {
  domain_name               = var.host
  subject_alternative_names = ["grafana.${var.host}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

locals {
  # Keyed by hostname, which is known at plan time; the record values aren't.
  validation = { for o in aws_acm_certificate.this.domain_validation_options : o.domain_name => o }
}

resource "aws_route53_record" "validation" {
  for_each = toset([var.host, "grafana.${var.host}"])

  zone_id         = data.aws_route53_zone.main.zone_id
  name            = local.validation[each.key].resource_record_name
  type            = local.validation[each.key].resource_record_type
  records         = [local.validation[each.key].resource_record_value]
  ttl             = 60
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "this" {
  certificate_arn         = aws_acm_certificate.this.arn
  validation_record_fqdns = [for r in aws_route53_record.validation : r.fqdn]
}
