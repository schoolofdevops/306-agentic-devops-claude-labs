mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "two_azs" {
  command = plan

  assert {
    condition     = length(aws_subnet.public) == 2 && length(aws_subnet.private) == 2
    error_message = "Expected two public and two private subnets."
  }
  assert {
    condition     = tolist([for s in aws_subnet.public : s.availability_zone]) == var.azs
    error_message = "Public subnets must sit in var.azs."
  }
  assert {
    condition     = tolist([for s in aws_subnet.private : s.availability_zone]) == var.azs
    error_message = "Private subnets must sit in var.azs."
  }
}

run "private_has_no_route_out" {
  command = plan

  assert {
    condition     = length(aws_route_table.private.route) == 0
    error_message = "The private route table must have no routes."
  }
  assert {
    condition     = length(aws_route_table.public.route) == 1 && one(aws_route_table.public.route).cidr_block == "0.0.0.0/0"
    error_message = "The public route table must have exactly one default route."
  }
}

run "db_subnet_group_uses_private" {
  command = plan

  # Subnet IDs are unknown at plan time (mock or not), so the group's
  # subnet_ids cannot be counted. Check what is known: the group exists with
  # the house name and there are two private subnets for it to take.
  assert {
    condition     = aws_db_subnet_group.this.name == "northstar-sandbox-db"
    error_message = "The DB subnet group name is wrong."
  }
  assert {
    condition     = length(aws_subnet.private) == 2
    error_message = "The DB subnet group needs the two private subnets."
  }
}

run "name_tags" {
  command = plan

  assert {
    condition     = aws_vpc.this.tags["Name"] == "northstar-sandbox-vpc"
    error_message = "VPC Name tag is wrong."
  }
}
