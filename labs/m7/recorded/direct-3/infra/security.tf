resource "aws_security_group" "orders" {
  name        = "${var.name}-orders-api"
  description = "orders-api host"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${var.name}-orders-api" }
}

resource "aws_security_group" "inventory" {
  name        = "${var.name}-inventory-api"
  description = "inventory-api host"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${var.name}-inventory-api" }
}

resource "aws_security_group" "db" {
  name        = "${var.name}-db"
  description = "PostgreSQL for orders-api"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${var.name}-db" }
}

# Browser access to the dashboard, from admin_cidrs only.
resource "aws_vpc_security_group_ingress_rule" "orders_http" {
  for_each          = toset(var.admin_cidrs)
  security_group_id = aws_security_group.orders.id
  description       = "orders dashboard"
  ip_protocol       = "tcp"
  from_port         = 8080
  to_port           = 8080
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "orders_ssh" {
  for_each          = toset(var.admin_cidrs)
  security_group_id = aws_security_group.orders.id
  description       = "ssh"
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "inventory_ssh" {
  for_each          = toset(var.admin_cidrs)
  security_group_id = aws_security_group.inventory.id
  description       = "ssh"
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
  cidr_ipv4         = each.value
}

# inventory-api is internal: only orders-api may call it.
resource "aws_vpc_security_group_ingress_rule" "inventory_from_orders" {
  security_group_id            = aws_security_group.inventory.id
  description                  = "orders-api to inventory-api"
  ip_protocol                  = "tcp"
  from_port                    = 8081
  to_port                      = 8081
  referenced_security_group_id = aws_security_group.orders.id
}

# Database: only orders-api.
resource "aws_vpc_security_group_ingress_rule" "db_from_orders" {
  security_group_id            = aws_security_group.db.id
  description                  = "postgres from orders-api"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.orders.id
}

# Hosts need outbound for image pulls, package installs and AWS APIs.
resource "aws_vpc_security_group_egress_rule" "orders_all" {
  security_group_id = aws_security_group.orders.id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "inventory_all" {
  security_group_id = aws_security_group.inventory.id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}
