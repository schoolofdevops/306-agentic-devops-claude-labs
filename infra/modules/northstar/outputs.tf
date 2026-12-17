output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "public_subnet_ids" {
  description = "IDs of the public subnets."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "IDs of the private subnets."
  value       = aws_subnet.private[*].id
}

output "hosts_sg_id" {
  description = "ID of the hosts security group."
  value       = aws_security_group.hosts.id
}

output "db_sg_id" {
  description = "ID of the database security group."
  value       = aws_security_group.db.id
}

output "bucket_name" {
  description = "Name of the assets bucket."
  value       = aws_s3_bucket.assets.bucket
}

output "bucket_arn" {
  description = "ARN of the assets bucket."
  value       = aws_s3_bucket.assets.arn
}

output "db_endpoint" {
  description = "Endpoint (host:port) of the orders database. The deploy step builds DATABASE_URL from it."
  value       = aws_db_instance.orders.endpoint
}

output "db_master_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the database master password."
  value       = try(aws_db_instance.orders.master_user_secret[0].secret_arn, null)
}

output "host_ids" {
  description = "IDs of the hosts."
  value       = aws_instance.host[*].id
}

output "host_private_ips" {
  description = "Private IP addresses of the hosts."
  value       = aws_instance.host[*].private_ip
}

output "host_public_ips" {
  description = "Public IP addresses of the hosts (empty strings when none)."
  value       = aws_instance.host[*].public_ip
}
