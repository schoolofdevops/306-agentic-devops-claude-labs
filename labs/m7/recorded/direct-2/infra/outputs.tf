output "vpc_id" {
  value = aws_vpc.main.id
}

output "bucket_name" {
  value = aws_s3_bucket.app.id
}

output "db_endpoint" {
  value = aws_db_instance.orders.endpoint
}

output "db_secret_arn" {
  value = aws_db_instance.orders.master_user_secret[0].secret_arn
}

output "orders_api_private_ip" {
  value = aws_instance.orders_api.private_ip
}

output "inventory_api_private_ip" {
  description = "Use for INVENTORY_API_URL=http://<ip>:8081 on orders-api."
  value       = aws_instance.inventory_api.private_ip
}
