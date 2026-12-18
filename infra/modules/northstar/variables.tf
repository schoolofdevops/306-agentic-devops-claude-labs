variable "environment" {
  type        = string
  description = "Environment name, used in Name tags and resource identifiers."
  default     = "sandbox"
}

variable "owner" {
  type        = string
  description = "Owner tag value."
  default     = "platform-team"
}

variable "tags" {
  type        = map(string)
  description = "Extra tags merged into every taggable resource."
  default     = {}
}

variable "azs" {
  type        = list(string)
  description = "Exactly two availability zones (a database subnet group needs two)."

  validation {
    condition     = length(var.azs) == 2
    error_message = "azs must contain exactly two availability zones."
  }
}

variable "vpc_cidr" {
  type        = string
  description = "CIDR block of the VPC."
  default     = "10.20.0.0/16"
}

variable "public_subnet_cidrs" {
  type        = list(string)
  description = "CIDR blocks of the two public subnets."
  default     = ["10.20.0.0/24", "10.20.1.0/24"]
}

variable "private_subnet_cidrs" {
  type        = list(string)
  description = "CIDR blocks of the two private subnets."
  default     = ["10.20.10.0/24", "10.20.11.0/24"]
}

variable "admin_cidrs" {
  type        = list(string)
  description = "CIDR blocks allowed to reach the hosts on the admin ports. Never the whole internet."

  validation {
    condition     = length(var.admin_cidrs) > 0
    error_message = "admin_cidrs must not be empty."
  }

  validation {
    condition     = alltrue([for c in var.admin_cidrs : can(cidrhost(c, 0))])
    error_message = "Every admin_cidrs entry must be a valid CIDR block."
  }

  validation {
    condition     = !contains(var.admin_cidrs, "0.0.0.0/0") && !contains(var.admin_cidrs, "::/0")
    error_message = "admin_cidrs must not contain 0.0.0.0/0 or ::/0."
  }
}

variable "bucket_name" {
  type        = string
  description = "Name of the assets bucket."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "bucket_name must be 3-63 characters: lowercase letters, digits, dots and hyphens."
  }
}

variable "ami_id" {
  type        = string
  description = "AMI for the hosts."

  validation {
    condition     = can(regex("^ami-", var.ami_id))
    error_message = "ami_id must start with ami-."
  }
}

variable "instance_type" {
  type        = string
  description = "Instance type of the hosts."
  default     = "t3.micro"

  validation {
    condition     = contains(["t3.micro", "t4g.micro"], var.instance_type)
    error_message = "instance_type must be t3.micro or t4g.micro."
  }
}

variable "host_count" {
  type        = number
  description = "Number of hosts, spread round-robin over the public subnets (both availability zones)."
  default     = 2

  validation {
    condition     = var.host_count >= 1 && var.host_count <= 6 && floor(var.host_count) == var.host_count
    error_message = "host_count must be a whole number from 1 to 6."
  }
}

variable "key_name" {
  type        = string
  description = "Optional EC2 key pair name."
  default     = null
}

variable "assign_public_ip" {
  type        = bool
  description = "Give the hosts a public IP address."
  default     = false
}

variable "db_deletion_protection" {
  type        = bool
  description = "Enable deletion protection on the database."
  default     = true
}

variable "db_skip_final_snapshot" {
  type        = bool
  description = "Skip the final snapshot when the database is deleted."
  default     = false
}

variable "bucket_force_destroy" {
  type        = bool
  description = "Allow the assets bucket to be destroyed while it holds objects."
  default     = false
}
