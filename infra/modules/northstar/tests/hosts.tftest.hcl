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

run "three_hosts_spread_over_both_azs" {
  command = plan

  variables {
    host_count = 3
  }

  assert {
    condition     = length(aws_instance.host) == 3
    error_message = "host_count = 3 must plan three hosts."
  }
  assert {
    condition     = aws_instance.host[0].tags["Name"] == "northstar-sandbox-host-1" && aws_instance.host[2].tags["Name"] == "northstar-sandbox-host-3"
    error_message = "Host Name tags must be numbered 1..N."
  }
  assert {
    condition     = alltrue([for h in aws_instance.host : h.metadata_options[0].http_tokens == "required" && h.root_block_device[0].encrypted == true])
    error_message = "The extra host must be hardened like the others."
  }
}

run "host_count_is_bounded" {
  command = plan

  variables {
    host_count = 0
  }

  expect_failures = [var.host_count]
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
