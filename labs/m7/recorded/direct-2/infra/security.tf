resource "aws_security_group" "orders" {
  name_prefix = "${var.name}-orders-"
  description = "orders-api host"
  vpc_id      = aws_vpc.main.id

  lifecycle { create_before_destroy = true }
}

resource "aws_security_group" "inventory" {
  name_prefix = "${var.name}-inventory-"
  description = "inventory-api host"
  vpc_id      = aws_vpc.main.id

  lifecycle { create_before_destroy = true }
}

resource "aws_security_group" "db" {
  name_prefix = "${var.name}-db-"
  description = "PostgreSQL"
  vpc_id      = aws_vpc.main.id

  lifecycle { create_before_destroy = true }
}

resource "aws_vpc_security_group_ingress_rule" "orders_from_cidrs" {
  for_each          = toset(var.orders_ingress_cidrs)
  security_group_id = aws_security_group.orders.id
  description       = "orders-api from allowed CIDR"
  ip_protocol       = "tcp"
  from_port         = 8080
  to_port           = 8080
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "inventory_from_orders" {
  security_group_id            = aws_security_group.inventory.id
  description                  = "inventory-api from orders-api"
  ip_protocol                  = "tcp"
  from_port                    = 8081
  to_port                      = 8081
  referenced_security_group_id = aws_security_group.orders.id
}

resource "aws_vpc_security_group_ingress_rule" "db_from_orders" {
  security_group_id            = aws_security_group.db.id
  description                  = "PostgreSQL from orders-api"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.orders.id
}

# Hosts need outbound for SSM, package installs and image pulls.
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
