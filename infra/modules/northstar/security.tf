locals {
  admin_ports = [22, 8080, 8081]

  admin_rules = {
    for pair in setproduct(var.admin_cidrs, local.admin_ports) :
    "${pair[0]}-${pair[1]}" => { cidr = pair[0], port = pair[1] }
  }
}

resource "aws_security_group" "hosts" {
  name        = "${local.name}-hosts"
  description = "Northstar hosts"
  vpc_id      = aws_vpc.this.id

  tags = merge(local.tags, { Name = "${local.name}-hosts" })
}

resource "aws_security_group" "db" {
  name        = "${local.name}-db"
  description = "Northstar orders database"
  vpc_id      = aws_vpc.this.id

  tags = merge(local.tags, { Name = "${local.name}-db" })
}

resource "aws_vpc_security_group_ingress_rule" "admin" {
  for_each = local.admin_rules

  security_group_id = aws_security_group.hosts.id
  description       = "Admin access on port ${each.value.port} from ${each.value.cidr}"
  cidr_ipv4         = each.value.cidr
  ip_protocol       = "tcp"
  from_port         = each.value.port
  to_port           = each.value.port

  tags = merge(local.tags, { Name = "${local.name}-admin-${each.value.port}" })
}

resource "aws_vpc_security_group_ingress_rule" "db_from_hosts" {
  security_group_id            = aws_security_group.db.id
  description                  = "PostgreSQL from the Northstar hosts"
  referenced_security_group_id = aws_security_group.hosts.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432

  tags = merge(local.tags, { Name = "${local.name}-db-from-hosts" })
}

resource "aws_vpc_security_group_egress_rule" "hosts_all" {
  security_group_id = aws_security_group.hosts.id
  description       = "Hosts reach package repos and patching"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"

  tags = merge(local.tags, { Name = "${local.name}-hosts-egress" })
}
