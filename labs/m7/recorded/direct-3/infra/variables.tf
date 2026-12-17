variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  description = "Name prefix for resources."
  type        = string
  default     = "northstar"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "admin_cidrs" {
  description = "CIDRs allowed to reach SSH (22) and the orders dashboard (8080), e.g. your public IP as 203.0.113.7/32. Required; no default on purpose."
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && !contains(var.admin_cidrs, "0.0.0.0/0")
    error_message = "admin_cidrs must be non-empty and must not contain 0.0.0.0/0."
  }
}

variable "ssh_key_name" {
  description = "Name of an existing EC2 key pair used for SSH."
  type        = string
}

variable "instance_type" {
  type    = string
  default = "t3.small"
}

variable "orders_api_image" {
  description = "Container image for orders-api (e.g. an ECR URI with tag). Must be pullable by the host."
  type        = string
}

variable "inventory_api_image" {
  description = "Container image for inventory-api."
  type        = string
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage" {
  type    = number
  default = 20
}

variable "db_deletion_protection" {
  type    = bool
  default = false
}
