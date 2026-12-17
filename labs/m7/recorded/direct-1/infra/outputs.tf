output "orders_public_ip" {
  value = aws_instance.app["orders"].public_ip
}

output "inventory_private_ip" {
  description = "Use for INVENTORY_API_URL=http://<ip>:8081 in orders-api."
  value       = aws_instance.app["inventory"].private_ip
}

output "db_endpoint" {
  value = aws_db_instance.orders.address
}

output "db_secret_arn" {
  description = "Secrets Manager secret holding the generated DB master password."
  value       = aws_db_instance.orders.master_user_secret[0].secret_arn
}

output "assets_bucket" {
  value = aws_s3_bucket.assets.id
}
