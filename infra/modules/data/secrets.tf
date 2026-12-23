# Passwords are ephemeral and go only into write-only arguments, so they never
# reach state or a plan. They are written when secret_version changes.
ephemeral "random_password" "this" {
  for_each = toset(["db-app", "valkey", "jwt", "grafana", "grafana-viewer"])
  length   = 48
  special  = false
}

resource "aws_secretsmanager_secret" "this" {
  #checkov:skip=CKV_AWS_149:AWS-managed key, so readers need no key permissions
  #checkov:skip=CKV2_AWS_57:Rotated by raising secret_version; RDS rotates the master password
  for_each                = toset(["db-app", "db-master", "valkey", "jwt", "grafana", "grafana-viewer"])
  name                    = "rwp/${var.env}/${each.key}"
  recovery_window_in_days = var.secret_recovery_days
}

resource "aws_secretsmanager_secret_version" "db_app" {
  secret_id = aws_secretsmanager_secret.this["db-app"].id
  secret_string_wo = jsonencode({
    host     = aws_db_instance.this.address
    port     = tostring(aws_db_instance.this.port)
    dbname   = local.db_name
    username = local.db_user
    password = ephemeral.random_password.this["db-app"].result
  })
  secret_string_wo_version = var.secret_version
}

resource "aws_secretsmanager_secret_version" "db_master" {
  # Not secret, but write-only too: a plan then never has to read a secret value.
  secret_id = aws_secretsmanager_secret.this["db-master"].id
  secret_string_wo = jsonencode({
    host       = aws_db_instance.this.address
    port       = tostring(aws_db_instance.this.port)
    dbname     = local.db_name
    secret_arn = aws_db_instance.this.master_user_secret[0].secret_arn
  })
  secret_string_wo_version = var.secret_version

  lifecycle {
    replace_triggered_by = [aws_db_instance.this.id]
  }
}

# The same ephemeral value as the replication group's AUTH token. If an apply
# creates the group but fails here, raise secret_version and apply again.
resource "aws_secretsmanager_secret_version" "valkey" {
  secret_id = aws_secretsmanager_secret.this["valkey"].id
  secret_string_wo = jsonencode({
    addr     = "${aws_elasticache_replication_group.this.primary_endpoint_address}:${aws_elasticache_replication_group.this.port}"
    password = ephemeral.random_password.this["valkey"].result
  })
  secret_string_wo_version = var.secret_version

  # A replaced group gets a new token, so the secret must be rewritten.
  lifecycle {
    replace_triggered_by = [aws_elasticache_replication_group.this.id]
  }
}

resource "aws_secretsmanager_secret_version" "jwt" {
  secret_id                = aws_secretsmanager_secret.this["jwt"].id
  secret_string_wo         = jsonencode({ secret = ephemeral.random_password.this["jwt"].result })
  secret_string_wo_version = var.secret_version
}

resource "aws_secretsmanager_secret_version" "grafana" {
  secret_id = aws_secretsmanager_secret.this["grafana"].id
  secret_string_wo = jsonencode({
    username = "admin"
    password = ephemeral.random_password.this["grafana"].result
  })
  secret_string_wo_version = var.secret_version
}

# The read-only login that may be given to other people.
resource "aws_secretsmanager_secret_version" "grafana_viewer" {
  secret_id = aws_secretsmanager_secret.this["grafana-viewer"].id
  secret_string_wo = jsonencode({
    username = "viewer"
    password = ephemeral.random_password.this["grafana-viewer"].result
  })
  secret_string_wo_version = var.secret_version
}
