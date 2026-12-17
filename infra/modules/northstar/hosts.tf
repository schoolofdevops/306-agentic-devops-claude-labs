resource "aws_instance" "host" {
  count = var.host_count

  ami                         = var.ami_id
  instance_type               = var.instance_type
  key_name                    = var.key_name
  subnet_id                   = aws_subnet.public[count.index % length(aws_subnet.public)].id
  vpc_security_group_ids      = [aws_security_group.hosts.id]
  associate_public_ip_address = var.assign_public_ip

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = 8
  }

  tags = merge(local.tags, { Name = "${local.name}-host-${count.index + 1}" })
  # volume_tags and root_block_device tags conflict; volume_tags tags the root volume.
  volume_tags = merge(local.tags, { Name = "${local.name}-host-${count.index + 1}" })
}
