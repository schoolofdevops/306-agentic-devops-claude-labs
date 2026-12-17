output "orders_dashboard_url" {
  value = "http://${aws_instance.orders.public_ip}:8080"
}

output "ssh_orders" {
  value = "ssh ec2-user@${aws_instance.orders.public_ip}"
}

output "ssh_inventory" {
  value = "ssh ec2-user@${aws_instance.inventory.public_ip}"
}

output "assets_bucket" {
  value = aws_s3_bucket.assets.id
}

output "db_endpoint" {
  value = aws_db_instance.orders.address
}
