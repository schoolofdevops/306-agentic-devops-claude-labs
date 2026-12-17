mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "bucket_is_closed" {
  command = plan

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.assets.block_public_acls,
      aws_s3_bucket_public_access_block.assets.block_public_policy,
      aws_s3_bucket_public_access_block.assets.ignore_public_acls,
      aws_s3_bucket_public_access_block.assets.restrict_public_buckets,
    ])
    error_message = "All four public access block settings must be true."
  }
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.assets.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"
    error_message = "The bucket must use AES256 encryption."
  }
  assert {
    condition     = one(aws_s3_bucket_versioning.assets.versioning_configuration).status == "Enabled"
    error_message = "Versioning must be Enabled."
  }
  assert {
    condition     = one(aws_s3_bucket_ownership_controls.assets.rule).object_ownership == "BucketOwnerEnforced"
    error_message = "Ownership must be BucketOwnerEnforced."
  }
  assert {
    condition     = aws_s3_bucket.assets.bucket == var.bucket_name
    error_message = "The bucket name must be var.bucket_name."
  }
  assert {
    condition     = aws_s3_bucket.assets.force_destroy == false
    error_message = "force_destroy must default to false."
  }
}
