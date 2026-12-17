mock_provider "aws" {}

variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}

run "hosts_are_hardened" {
  command = plan

  assert {
    condition     = length(aws_instance.host) == 2
    error_message = "Expected two hosts."
  }
  assert {
    condition     = alltrue([for h in aws_instance.host : h.metadata_options[0].http_tokens == "required"])
    error_message = "IMDSv2 must be required on every host."
  }
  assert {
    condition = alltrue([
      for h in aws_instance.host :
      h.root_block_device[0].encrypted == true && h.root_block_device[0].volume_type == "gp3" && h.root_block_device[0].volume_size == 8
    ])
    error_message = "Root volume must be encrypted gp3, 8 GB."
  }
  assert {
    condition     = alltrue([for h in aws_instance.host : h.associate_public_ip_address == false])
    error_message = "Hosts must have no public IP by default."
  }
}

run "public_ip_when_asked" {
  command = plan

  variables {
    assign_public_ip = true
  }

  assert {
    condition     = alltrue([for h in aws_instance.host : h.associate_public_ip_address == true])
    error_message = "assign_public_ip = true must give the hosts a public IP."
  }
}
