# Sandbox AWS account root. Local state, no backend.
provider "aws" {
  region = "us-east-1"

  default_tags {
    tags = {
      Project     = "northstar"
      Environment = "sandbox"
      Owner       = "platform-team"
      ManagedBy   = "terraform"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

data "aws_ssm_parameter" "al2023_ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

module "northstar" {
  source = "../../modules/northstar"

  azs              = slice(data.aws_availability_zones.available.names, 0, 2)
  ami_id           = data.aws_ssm_parameter.al2023_ami.value
  bucket_name      = "northstar-sandbox-assets-${data.aws_caller_identity.current.account_id}"
  assign_public_ip = true
  admin_cidrs      = var.admin_cidrs
  key_name         = var.key_name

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
