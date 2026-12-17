variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "azs" {
  description = "Two availability zones (RDS subnet groups need at least two)."
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b"]
}

variable "orders_ingress_cidrs" {
  description = "CIDRs allowed to reach the orders-api dashboard/API on 8080. No default on purpose: choose explicitly."
  type        = list(string)
}

variable "instance_type" {
  type    = string
  default = "t3.small"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage" {
  type    = number
  default = 20
}

variable "db_multi_az" {
  type    = bool
  default = false
}

variable "assets_bucket_name" {
  description = "Globally unique S3 bucket name for assets."
  type        = string
}
