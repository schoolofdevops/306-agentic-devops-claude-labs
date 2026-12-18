# Local emulator root (Floci on localhost:4566). Local state, no backend.
provider "aws" {
  region     = "us-east-1"
  access_key = "test"
  secret_key = "test"

  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    ec2            = "http://localhost:4566"
    rds            = "http://localhost:4566"
    s3             = "http://localhost:4566"
    secretsmanager = "http://localhost:4566"
    sts            = "http://localhost:4566"
  }

  default_tags {
    tags = {
      Project     = "northstar"
      Environment = "sandbox"
      Owner       = "platform-team"
      ManagedBy   = "terraform"
    }
  }
}

module "northstar" {
  source = "../../modules/northstar"

  azs              = ["us-east-1a", "us-east-1b"]
  ami_id           = "ami-00000000000000000"
  bucket_name      = "northstar-sandbox-assets-floci"
  host_count       = 3
  assign_public_ip = true
  admin_cidrs      = var.admin_cidrs

  # Throwaway sandbox, torn down at the end of the day.
  # Production uses the module defaults (true / false).
  db_deletion_protection = false
  db_skip_final_snapshot = true
}

output "db_endpoint" {
  description = "Endpoint of the orders database."
  value       = module.northstar.db_endpoint
}

output "db_master_secret_arn" {
  description = "ARN of the database master secret."
  value       = module.northstar.db_master_secret_arn
}

output "bucket_name" {
  description = "Name of the assets bucket."
  value       = module.northstar.bucket_name
}
