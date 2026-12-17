mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "admin_cidrs_refuses_ipv4_world" {
  command = plan
  variables {
    admin_cidrs = ["0.0.0.0/0"]
  }
  expect_failures = [var.admin_cidrs]
}

run "admin_cidrs_refuses_ipv6_world" {
  command = plan
  variables {
    admin_cidrs = ["::/0"]
  }
  expect_failures = [var.admin_cidrs]
}

run "admin_cidrs_refuses_empty" {
  command = plan
  variables {
    admin_cidrs = []
  }
  expect_failures = [var.admin_cidrs]
}

run "azs_refuses_one" {
  command = plan
  variables {
    azs = ["us-east-1a"]
  }
  expect_failures = [var.azs]
}

run "azs_refuses_three" {
  command = plan
  variables {
    azs = ["us-east-1a", "us-east-1b", "us-east-1c"]
  }
  expect_failures = [var.azs]
}

run "instance_type_refuses_t3_large" {
  command = plan
  variables {
    instance_type = "t3.large"
  }
  expect_failures = [var.instance_type]
}

run "ami_refuses_bad_id" {
  command = plan
  variables {
    ami_id = "foo"
  }
  expect_failures = [var.ami_id]
}

run "defaults_are_safe" {
  command = plan

  assert {
    condition     = var.db_deletion_protection == true
    error_message = "db_deletion_protection must default to true"
  }
  assert {
    condition     = var.db_skip_final_snapshot == false
    error_message = "db_skip_final_snapshot must default to false"
  }
  assert {
    condition     = var.assign_public_ip == false
    error_message = "assign_public_ip must default to false"
  }
  assert {
    condition     = var.bucket_force_destroy == false
    error_message = "bucket_force_destroy must default to false"
  }
}
