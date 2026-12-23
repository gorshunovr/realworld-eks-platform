locals {
  name    = "rwp-${var.env}"
  db_name = "realworld"
  db_user = "realworld_app" # created by `api migrate`, not by Terraform
}

# ---------- Network access: nodes (and therefore pods) only
resource "aws_security_group" "this" {
  #checkov:skip=CKV2_AWS_5:Attached below to the database and the cache
  for_each    = { db = 5432, valkey = 6379 }
  name        = "${local.name}-${each.key}"
  description = "${each.key} from the cluster nodes"
  vpc_id      = var.vpc_id
  tags        = { Name = "${local.name}-${each.key}" }
}

resource "aws_vpc_security_group_ingress_rule" "nodes" {
  for_each                     = { db = 5432, valkey = 6379 }
  security_group_id            = aws_security_group.this[each.key].id
  description                  = "From EKS nodes"
  referenced_security_group_id = var.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
}

# ---------- PostgreSQL
resource "aws_db_subnet_group" "this" {
  name       = "${local.name}-db"
  subnet_ids = var.database_subnet_ids
}

resource "aws_db_parameter_group" "this" {
  name   = "${local.name}-postgres17"
  family = "postgres17"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "500"
  }
}

# Created first, so RDS doesn't create them without a retention period.
resource "aws_cloudwatch_log_group" "db" {
  #checkov:skip=CKV_AWS_158:Default CloudWatch encryption; a customer key adds cost only
  #checkov:skip=CKV_AWS_338:7 days is the project's log retention
  for_each          = toset(["postgresql", "upgrade"])
  name              = "/aws/rds/instance/${local.name}-db/${each.key}"
  retention_in_days = 7
}

# A new suffix per build, so a rebuilt staging never collides with old snapshots.
resource "random_id" "final_snapshot" {
  byte_length = 4
}

resource "aws_db_instance" "this" {
  #checkov:skip=CKV_AWS_118:Enhanced monitoring needs another role and costs extra; Database Insights covers it
  #checkov:skip=CKV_AWS_157:Multi-AZ is a variable, on in prod
  #checkov:skip=CKV_AWS_161:The app uses a password from Secrets Manager
  #checkov:skip=CKV_AWS_293:Deletion protection is a variable, on in prod
  #checkov:skip=CKV_AWS_354:AWS-managed key is enough for query metrics
  identifier     = "${local.name}-db"
  engine         = "postgres"
  engine_version = "17"
  instance_class = var.db_instance_class
  db_name        = local.db_name

  username                    = "rwp_master"
  manage_master_user_password = true

  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  multi_az               = var.multi_az
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.this["db"].id]
  publicly_accessible    = false
  parameter_group_name   = aws_db_parameter_group.this.name

  backup_retention_period   = var.backup_retention_days # enables point-in-time recovery
  copy_tags_to_snapshot     = true
  deletion_protection       = var.deletion_protection
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name}-db-final-${random_id.final_snapshot.hex}"

  auto_minor_version_upgrade      = true
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  # Database Insights standard mode, 7 days: free.
  database_insights_mode                = "standard"
  performance_insights_enabled          = true
  performance_insights_retention_period = 7

  depends_on = [aws_cloudwatch_log_group.db]
}

# ---------- Valkey
resource "aws_elasticache_subnet_group" "this" {
  name       = "${local.name}-valkey"
  subnet_ids = var.database_subnet_ids
}

resource "aws_elasticache_replication_group" "this" {
  #checkov:skip=CKV2_AWS_50:failover is on in prod; staging runs one node on purpose
  #checkov:skip=CKV_AWS_31:TLS is required and the AUTH token set; checkov doesn't know auth_token_wo
  #checkov:skip=CKV_AWS_191:AWS-managed encryption; it is a cache
  replication_group_id = "${local.name}-valkey"
  description          = "${local.name} cache"
  engine               = "valkey"
  engine_version       = "8.1"
  # tflint-ignore: aws_elasticache_replication_group_default_parameter_group # nothing to tune
  parameter_group_name = "default.valkey8"
  node_type            = "cache.t4g.micro"
  port                 = 6379

  num_cache_clusters         = var.cache_nodes
  automatic_failover_enabled = var.cache_nodes > 1
  multi_az_enabled           = var.cache_nodes > 1

  subnet_group_name  = aws_elasticache_subnet_group.this.name
  security_group_ids = [aws_security_group.this["valkey"].id]

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  transit_encryption_mode    = "required"
  auth_token_wo              = ephemeral.random_password.this["valkey"].result
  auth_token_wo_version      = var.secret_version
  auth_token_update_strategy = "ROTATE"

  snapshot_retention_limit = var.cache_nodes > 1 ? 1 : 0
  apply_immediately        = true
}
