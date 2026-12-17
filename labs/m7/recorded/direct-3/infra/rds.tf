# Generated, never written in code. It lives in Terraform state (keep state private)
# and in SSM Parameter Store.
resource "random_password" "db" {
  length  = 32
  special = false # keeps it safe to embed in a DATABASE_URL
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "orders" {
  identifier        = "${var.name}-orders"
  engine            = "postgres"
  engine_version    = "16"
  instance_class    = var.db_instance_class
  allocated_storage = var.db_allocated_storage
  storage_type      = "gp3"
  storage_encrypted = true

  db_name  = "orders"
  username = "orders"
  password = random_password.db.result

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period    = 7
  auto_minor_version_upgrade = true
  deletion_protection        = var.db_deletion_protection
  skip_final_snapshot        = !var.db_deletion_protection
  final_snapshot_identifier  = var.db_deletion_protection ? "${var.name}-orders-final" : null
}

resource "aws_ssm_parameter" "db_password" {
  name  = "/${var.name}/orders-api/db-password"
  type  = "SecureString"
  value = random_password.db.result
}
