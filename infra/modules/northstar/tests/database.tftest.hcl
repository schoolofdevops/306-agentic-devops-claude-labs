mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "database_is_private_and_encrypted" {
  command = plan

  assert {
    condition     = aws_db_instance.orders.engine == "postgres"
    error_message = "Engine must be postgres."
  }
  assert {
    condition     = aws_db_instance.orders.instance_class == "db.t4g.micro"
    error_message = "Instance class must be db.t4g.micro."
  }
  assert {
    condition     = aws_db_instance.orders.allocated_storage == 20 && aws_db_instance.orders.storage_type == "gp3"
    error_message = "Storage must be 20 GB gp3."
  }
  assert {
    condition     = aws_db_instance.orders.publicly_accessible == false
    error_message = "The database must not be publicly accessible."
  }
  assert {
    condition     = aws_db_instance.orders.storage_encrypted == true
    error_message = "Storage must be encrypted."
  }
  assert {
    condition     = aws_db_instance.orders.manage_master_user_password == true
    error_message = "The master password must be managed by Secrets Manager."
  }
  assert {
    condition     = aws_db_instance.orders.backup_retention_period >= 1
    error_message = "Backups must be kept at least one day."
  }
  assert {
    condition     = aws_db_instance.orders.multi_az == false
    error_message = "Single AZ in the sandbox."
  }
  assert {
    condition     = aws_db_instance.orders.password == null && aws_db_instance.orders.password_wo == null
    error_message = "No password may be set in code."
  }
  # Not asserted: that vpc_security_group_ids holds the DB SG. Resource IDs are
  # unknown at plan time, so the wiring cannot be read in a plan-mode test.
  # The Floci plan in Task 7 shows it.
}

run "database_defaults_are_safe" {
  command = plan

  assert {
    condition     = aws_db_instance.orders.deletion_protection == true
    error_message = "deletion_protection must default to true."
  }
  assert {
    condition     = aws_db_instance.orders.skip_final_snapshot == false
    error_message = "skip_final_snapshot must default to false."
  }
  assert {
    condition     = aws_db_instance.orders.final_snapshot_identifier == "northstar-sandbox-orders-final"
    error_message = "The final snapshot identifier is wrong."
  }
}

run "database_overrides_apply" {
  command = plan

  variables {
    db_deletion_protection = false
    db_skip_final_snapshot = true
  }

  assert {
    condition     = aws_db_instance.orders.deletion_protection == false
    error_message = "deletion_protection override did not apply."
  }
  assert {
    condition     = aws_db_instance.orders.skip_final_snapshot == true
    error_message = "skip_final_snapshot override did not apply."
  }
}
