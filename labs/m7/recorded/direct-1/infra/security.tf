resource "aws_security_group" "orders" {
  name_prefix = "northstar-orders-"
  description = "orders-api host"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "northstar-orders" }
  lifecycle { create_before_destroy = true }
}

resource "aws_security_group" "inventory" {
  name_prefix = "northstar-inventory-"
  description = "inventory-api host"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "northstar-inventory" }
  lifecycle { create_before_destroy = true }
}

resource "aws_security_group" "db" {
  name_prefix = "northstar-db-"
  description = "orders PostgreSQL"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "northstar-db" }
  lifecycle { create_before_destroy = true }
}

# orders-api: reachable from the allowed CIDRs only.
resource "aws_vpc_security_group_ingress_rule" "orders_http" {
  for_each          = toset(var.orders_ingress_cidrs)
  security_group_id = aws_security_group.orders.id
  description       = "orders-api"
  ip_protocol       = "tcp"
  from_port         = 8080
  to_port           = 8080
  cidr_ipv4         = each.value
}

# inventory-api: only orders-api may call it.
resource "aws_vpc_security_group_ingress_rule" "inventory_from_orders" {
  security_group_id            = aws_security_group.inventory.id
  description                  = "orders-api to inventory-api"
  ip_protocol                  = "tcp"
  from_port                    = 8081
  to_port                      = 8081
  referenced_security_group_id = aws_security_group.orders.id
}

# PostgreSQL: only orders-api.
resource "aws_vpc_security_group_ingress_rule" "db_from_orders" {
  security_group_id            = aws_security_group.db.id
  description                  = "orders-api to PostgreSQL"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.orders.id
}

# Hosts need outbound for package installs, image pulls and SSM.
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
# No ingress on 22: shell access is via SSM Session Manager.
