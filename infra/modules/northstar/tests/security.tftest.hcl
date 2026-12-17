mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "no_rule_open_to_world" {
  command = plan

  assert {
    condition = alltrue([
      for r in aws_vpc_security_group_ingress_rule.admin : r.cidr_ipv4 != "0.0.0.0/0"
    ])
    error_message = "An admin rule is open to 0.0.0.0/0."
  }
  assert {
    condition = alltrue([
      for r in aws_vpc_security_group_ingress_rule.admin : r.cidr_ipv6 == null
    ])
    error_message = "An admin rule sets cidr_ipv6."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.db_from_hosts.cidr_ipv6 == null
    error_message = "The database rule sets cidr_ipv6."
  }
}

run "admin_ports" {
  command = plan

  variables {
    admin_cidrs = ["203.0.113.0/24", "198.51.100.0/24"]
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.admin) == 6
    error_message = "Expected 2 CIDRs x 3 ports = 6 admin rules."
  }
  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.admin : r.from_port]) == toset([22, 8080, 8081])
    error_message = "Admin ports must be 22, 8080 and 8081."
  }
}

run "db_only_from_hosts" {
  command = plan

  assert {
    condition     = aws_vpc_security_group_ingress_rule.db_from_hosts.from_port == 5432 && aws_vpc_security_group_ingress_rule.db_from_hosts.to_port == 5432
    error_message = "The database rule must be port 5432 only."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.db_from_hosts.cidr_ipv4 == null
    error_message = "The database rule must not use a CIDR."
  }
}

run "every_rule_has_description" {
  command = plan

  assert {
    condition = alltrue(concat(
      [for r in aws_vpc_security_group_ingress_rule.admin : r.description != null && r.description != ""],
      [aws_vpc_security_group_ingress_rule.db_from_hosts.description != null && aws_vpc_security_group_ingress_rule.db_from_hosts.description != ""],
      [aws_vpc_security_group_egress_rule.hosts_all.description != null && aws_vpc_security_group_egress_rule.hosts_all.description != ""],
    ))
    error_message = "Every security group rule needs a description."
  }
}
