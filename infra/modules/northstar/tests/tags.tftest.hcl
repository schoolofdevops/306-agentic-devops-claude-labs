mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

# No tags input and no provider default_tags: the module still tags everything.
run "module_tags_without_caller_tags" {
  command = plan

  assert {
    condition = alltrue([
      for t in [
        aws_vpc.this.tags,
        aws_subnet.public[0].tags,
        aws_security_group.hosts.tags,
        aws_s3_bucket.assets.tags,
        aws_db_instance.orders.tags,
        aws_instance.host[0].tags,
      ] : alltrue([for k in ["Project", "Environment", "Owner", "ManagedBy", "Name"] : contains(keys(t), k)])
    ])
    error_message = "Project, Environment, Owner, ManagedBy and Name must be on every taggable resource."
  }
  assert {
    condition     = aws_instance.host[0].tags["Name"] == "northstar-sandbox-host-1" && aws_instance.host[1].tags["Name"] == "northstar-sandbox-host-2"
    error_message = "Host Name tags are wrong."
  }
}

run "caller_tags_are_merged" {
  command = plan

  variables {
    tags = { CostCentre = "x" }
  }

  assert {
    condition = alltrue([
      for t in [
        aws_vpc.this.tags,
        aws_subnet.public[0].tags,
        aws_security_group.hosts.tags,
        aws_s3_bucket.assets.tags,
        aws_db_instance.orders.tags,
        aws_instance.host[0].tags,
      ] : t["CostCentre"] == "x"
    ])
    error_message = "var.tags must be merged into every taggable resource."
  }
}
