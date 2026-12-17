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

variable "key_name" {
  type        = string
  description = "Optional EC2 key pair name for the hosts."
  default     = null
}
