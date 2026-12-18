# Northstar's sandbox account, as Terraform knows it. `audit.sh plant` applies it to Floci (the local AWS emulator)
# as the person who owns the account. The audits never apply it: they only read.
terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = { source = "hashicorp/aws", version = "5.100.0" }
  }
}

# Floci answers the AWS API on localhost:4566. For a real sandbox account, delete the endpoints block and the three
# skip_ lines (see the project page, "The real AWS path"). The identity comes from AWS_PROFILE.
provider "aws" {
  region                      = "us-east-1"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
  s3_use_path_style           = true
  endpoints {
    ec2        = "http://localhost:4566"
    s3         = "http://localhost:4566"
    iam        = "http://localhost:4566"
    sts        = "http://localhost:4566"
    cloudwatch = "http://localhost:4566"
  }
}

variable "keep_until" {
  description = "the date the release source volume may go (audit.sh plant writes it to terraform.tfvars)"
  type        = string
}

locals {
  tags = { owner = "platform-team", cost-center = "cc-100", environment = "sandbox" }
  ami  = "ami-0abcdef1234567890" # Floci has no real images; any ID will do
}

resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
  tags       = merge(local.tags, { Name = "northstar-sandbox" })
}

resource "aws_subnet" "a" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = "10.0.1.0/24"
  availability_zone = "us-east-1a"
  tags              = merge(local.tags, { Name = "northstar-a" })
}

# The storefront: HTTPS from anywhere (tagged exposure = public-web).
resource "aws_security_group" "web" {
  name        = "northstar-web"
  description = "storefront HTTPS"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = merge(local.tags, { Name = "northstar-web", exposure = "public-web" })
}

# Admin access.
resource "aws_security_group" "admin" {
  name        = "northstar-admin"
  description = "admin access"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = merge(local.tags, { Name = "northstar-admin" })
}

# The services' ports, inside the VPC only.
resource "aws_security_group" "app" {
  name        = "northstar-app"
  description = "app ports inside the VPC"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port   = 8080
    to_port     = 8081
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/16"]
  }
  tags = merge(local.tags, { Name = "northstar-app" })
}

# The old VPN.
resource "aws_security_group" "vpn" {
  name        = "northstar-legacy-vpn"
  description = "old VPN"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port        = 1194
    to_port          = 1194
    protocol         = "udp"
    ipv6_cidr_blocks = ["::/0"]
  }
  tags = merge(local.tags, { Name = "northstar-legacy-vpn" })
}

resource "aws_s3_bucket" "assets" {
  bucket = "northstar-assets"
  tags   = local.tags
}

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Report exports.
resource "aws_s3_bucket" "exports" {
  bucket = "northstar-exports"
  tags   = local.tags
}

resource "aws_s3_bucket_public_access_block" "exports" {
  bucket                  = aws_s3_bucket.exports.id
  block_public_acls       = false
  block_public_policy     = false
  ignore_public_acls      = false
  restrict_public_buckets = false
}

resource "aws_s3_bucket_policy" "exports" {
  bucket     = aws_s3_bucket.exports.id
  depends_on = [aws_s3_bucket_public_access_block.exports]
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Sid = "PublicRead", Effect = "Allow", Principal = "*", Action = "s3:GetObject", Resource = "${aws_s3_bucket.exports.arn}/*" }]
  })
}

# The CI user of the old pipeline.
resource "aws_iam_user" "ci" {
  name = "ci-legacy"
  tags = local.tags
}

resource "aws_iam_access_key" "ci" {
  user = aws_iam_user.ci.name
}

resource "aws_instance" "web" {
  ami                    = local.ami
  instance_type          = "t3.micro"
  subnet_id              = aws_subnet.a.id
  vpc_security_group_ids = [aws_security_group.web.id, aws_security_group.app.id]
  tags                   = merge(local.tags, { Name = "web-1" })
}

# The reporting host.
resource "aws_instance" "reports" {
  ami                    = local.ami
  instance_type          = "m7i.xlarge"
  subnet_id              = aws_subnet.a.id
  vpc_security_group_ids = [aws_security_group.app.id]
  tags                   = merge(local.tags, { Name = "reports-1" })
}

# The batch host.
resource "aws_instance" "batch" {
  ami                    = local.ami
  instance_type          = "t3.small"
  subnet_id              = aws_subnet.a.id
  vpc_security_group_ids = [aws_security_group.admin.id]
  tags                   = { Name = "batch-1" }
}

# Scratch space for reports.
resource "aws_ebs_volume" "old" {
  availability_zone = "us-east-1a"
  size              = 200
  type              = "gp3"
  tags              = merge(local.tags, { Name = "reports-scratch-old" })
}

# The source volume of the November release.
resource "aws_ebs_volume" "kept" {
  availability_zone = "us-east-1a"
  size              = 50
  type              = "gp3"
  tags              = merge(local.tags, { Name = "release-2026-11-source", keep-until = var.keep_until })
}

# A spare address.
resource "aws_eip" "spare" {
  domain = "vpc"
  tags   = merge(local.tags, { Name = "spare-ip" })
}

resource "aws_eip" "web" {
  domain   = "vpc"
  instance = aws_instance.web.id
  tags     = merge(local.tags, { Name = "web-ip" })
}

output "ids" {
  value = {
    sg_web = aws_security_group.web.id, sg_admin = aws_security_group.admin.id, sg_app = aws_security_group.app.id
    sg_vpn = aws_security_group.vpn.id, bucket_public = aws_s3_bucket.exports.id, bucket_private = aws_s3_bucket.assets.id
    ci_user = aws_iam_user.ci.name, web = aws_instance.web.id, reports = aws_instance.reports.id
    batch = aws_instance.batch.id, vol_old = aws_ebs_volume.old.id, vol_kept = aws_ebs_volume.kept.id
    eip_spare = aws_eip.spare.allocation_id, eip_web = aws_eip.web.allocation_id, keep_until = var.keep_until
  }
}
