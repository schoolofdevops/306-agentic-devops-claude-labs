data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_instance" "inventory" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public[1].id
  vpc_security_group_ids = [aws_security_group.inventory.id]
  key_name               = var.ssh_key_name

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required" # IMDSv2 only
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 16
    encrypted   = true
  }

  user_data = templatefile("${path.module}/templates/inventory.sh.tftpl", {
    image = var.inventory_api_image
  })
  user_data_replace_on_change = true

  tags = { Name = "${var.name}-inventory-api" }
}

resource "aws_instance" "orders" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public[0].id
  vpc_security_group_ids = [aws_security_group.orders.id]
  key_name               = var.ssh_key_name
  iam_instance_profile   = aws_iam_instance_profile.orders.name

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 16
    encrypted   = true
  }

  user_data = templatefile("${path.module}/templates/orders.sh.tftpl", {
    image         = var.orders_api_image
    region        = var.region
    db_host       = aws_db_instance.orders.address
    db_password_p = aws_ssm_parameter.db_password.name
    inventory_url = "http://${aws_instance.inventory.private_ip}:8081"
  })
  user_data_replace_on_change = true

  tags = { Name = "${var.name}-orders-api" }
}
