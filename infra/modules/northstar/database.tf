resource "aws_db_instance" "orders" {
  identifier = "${local.name}-orders"
  db_name    = "orders"
  username   = "orders_admin"

  # The password lives in Secrets Manager; it is never set in code or variables.
  manage_master_user_password = true

  engine            = "postgres"
  instance_class    = "db.t4g.micro"
  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true
  multi_az          = false

  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false

  backup_retention_period   = 1
  deletion_protection       = var.db_deletion_protection
  skip_final_snapshot       = var.db_skip_final_snapshot
  final_snapshot_identifier = "${local.name}-orders-final"

  tags = merge(local.tags, { Name = "${local.name}-orders" })
}
