# Northstar AWS Module Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One reusable Terraform module (`infra/modules/northstar/`) and two local-state roots (`floci`, `aws`) that create a network, closed security groups, an assets bucket, a PostgreSQL database and two hosts.

**Architecture:** A flat module with one file per area, no provider and no backend. Each root holds the provider and one module call. Tests are `command = plan` with `mock_provider "aws"`, written before the code they check.

**Tech Stack:** Terraform 1.12.2, `hashicorp/aws ~> 5.100`, Floci (`http://localhost:4566`), `plan-review.py` and `conftest` from the `terraform-house-style` skill.

**Spec:** `docs/superpowers/specs/2026-12-17-northstar-aws-module-design.md`

## Global Constraints

- **Never run** `terraform apply`, `destroy`, `import`, `state rm` or `state mv`, not even against Floci. Run `fmt`, `validate`, `test` and `plan` only.
- `versions.tf`: `required_version = ">= 1.12"` and `hashicorp/aws` `~> 5.100`.
- The module has no `provider` block, no `backend` block, and no data source that needs a live API.
- Every variable has a `type` and a `description`.
- Region `us-east-1`. Root `default_tags`: `Project = "northstar"`, `Environment = "sandbox"`, `Owner = "platform-team"`, `ManagedBy = "terraform"`.
- The module also merges `var.tags` into every taggable resource. Every taggable resource gets `Name = "northstar-${var.environment}-<what>"`.
- No NAT gateway. No ingress from `0.0.0.0/0` or `::/0` on any port. Rules are separate `aws_vpc_security_group_ingress_rule` and `aws_vpc_security_group_egress_rule` resources with a `description`.
- Both roots use local state (no S3 backend). Both set `db_deletion_protection = false` and `db_skip_final_snapshot = true` with a comment saying why. The module defaults stay `true` and `false`.
- The deploy step builds `DATABASE_URL`, not this module. The module outputs `db_endpoint` and `db_master_secret_arn`.
- Run all commands from the repo root unless a step says otherwise. The tests need `terraform init` in the module directory first.

## Review Focus

Failure modes the spec implies that the main tasks do not exercise by name. Each has a test in the task that owns it.

1. `admin_cidrs = []` must be refused, not accepted as "no admin access" (Task 1).
2. An IPv6 world CIDR such as `::/0` in `admin_cidrs` must be refused (Task 1).
3. `azs` with one or three entries must be refused, since a database subnet group needs exactly two (Task 1).
4. A caller that passes no `tags` and no provider `default_tags` still gets `Name` and the module tags on every taggable resource (Task 6).
5. The `db_deletion_protection` and `db_skip_final_snapshot` defaults are `true` and `false`, so a production call with no overrides is safe (Task 5).

---

## File structure

| File | Responsibility |
|---|---|
| `infra/modules/northstar/versions.tf` | `required_version`, `required_providers` |
| `infra/modules/northstar/variables.tf` | All inputs and validations |
| `infra/modules/northstar/network.tf` | VPC, subnets, IGW, route tables, DB subnet group |
| `infra/modules/northstar/security.tf` | Hosts SG, database SG, and their rules |
| `infra/modules/northstar/storage.tf` | Assets bucket and its four controls |
| `infra/modules/northstar/database.tf` | `aws_db_instance` |
| `infra/modules/northstar/hosts.tf` | Two `aws_instance` |
| `infra/modules/northstar/outputs.tf` | Outputs listed in Task 6 |
| `infra/modules/northstar/tests/*.tftest.hcl` | One test file per area |
| `infra/envs/floci/{versions,main,variables}.tf`, `terraform.tfvars.example` | Floci root |
| `infra/envs/aws/{versions,main,variables}.tf`, `terraform.tfvars.example` | Sandbox root |

Terraform test files cannot include each other, so every `.tftest.hcl` starts with the same `mock_provider` and `variables {}` baseline given in Task 1.

---

### Task 1: Module skeleton, inputs and validations

**Files:**
- Create: `infra/modules/northstar/versions.tf`, `variables.tf`, `tests/variables.tftest.hcl`
- Also create: `.gitignore` entries for `.terraform/`, `*.tfstate*`, `tfplan`, `plan.json`, `terraform.tfvars` (modify the existing `.gitignore`)

**Interfaces:**
- Produces these variables, used by every later task:
  - `environment: string` (default `"sandbox"`), `owner: string` (default `"platform-team"`), `tags: map(string)` (default `{}`)
  - `azs: list(string)`, exactly 2, no default
  - `vpc_cidr: string` (default `"10.20.0.0/16"`), `public_subnet_cidrs: list(string)` (default `["10.20.0.0/24","10.20.1.0/24"]`), `private_subnet_cidrs: list(string)` (default `["10.20.10.0/24","10.20.11.0/24"]`)
  - `admin_cidrs: list(string)`, no default, non-empty, no `0.0.0.0/0` or `::/0`
  - `bucket_name: string` (lowercase, 3-63 chars)
  - `ami_id: string` (must match `^ami-`), `instance_type: string` (default `"t3.micro"`, allowed `t3.micro` and `t4g.micro`), `key_name: string` (default `null`), `assign_public_ip: bool` (default `false`)
  - `db_deletion_protection: bool` (default `true`), `db_skip_final_snapshot: bool` (default `false`), `bucket_force_destroy: bool` (default `false`)
- Test baseline used by every test file (copy this `variables {}` block to the top of each):

```hcl
mock_provider "aws" {}
variables {
  azs         = ["us-east-1a", "us-east-1b"]
  admin_cidrs = ["203.0.113.0/24"]
  bucket_name = "northstar-test-assets"
  ami_id      = "ami-0123456789abcdef0"
}
```

- [ ] **Step 1: Write the failing test.** `tests/variables.tftest.hcl` has these `run` blocks (`command = plan`). `expect_failures` names the variable:
  - `admin_cidrs_refuses_ipv4_world`: `admin_cidrs = ["0.0.0.0/0"]`, expects `var.admin_cidrs`.
  - `admin_cidrs_refuses_ipv6_world`: `["::/0"]`, expects `var.admin_cidrs`.
  - `admin_cidrs_refuses_empty`: `[]`, expects `var.admin_cidrs`.
  - `azs_refuses_one_and_three`: two runs, expects `var.azs`.
  - `instance_type_refuses_t3_large`: `"t3.large"`, expects `var.instance_type`.
  - `ami_refuses_bad_id`: `"foo"`, expects `var.ami_id`.
  - `defaults_are_safe`: asserts the planned values of `var.db_deletion_protection == true`, `var.db_skip_final_snapshot == false`, `var.assign_public_ip == false`, `var.bucket_force_destroy == false`.
- [ ] **Step 2: Run it and see it fail.** `cd infra/modules/northstar && terraform init -backend=false && terraform test`. Expected: errors that the variables are not declared.
- [ ] **Step 3: Write `versions.tf` and `variables.tf`** as the Interfaces block specifies. `admin_cidrs` validation uses `can(cidrhost(c, 0))` for every element, plus `!contains(var.admin_cidrs, "0.0.0.0/0")` and `!contains(var.admin_cidrs, "::/0")`. Update `.gitignore`.
- [ ] **Step 4: Run `terraform fmt -check -recursive && terraform validate && terraform test`.** Expected: `7 passed, 0 failed` (counts the run blocks; adjust if you split them differently).
- [ ] **Step 5: Commit** `git add infra .gitignore && git commit -m "feat(infra): module inputs and validations"`.

### Task 2: Network

**Files:** Create `infra/modules/northstar/network.tf`, `tests/network.tftest.hcl`.

**Interfaces:**
- Consumes: `azs`, `vpc_cidr`, `public_subnet_cidrs`, `private_subnet_cidrs`, `environment`, `tags`.
- Produces (resource addresses used by later tasks): `aws_vpc.this`, `aws_subnet.public[0..1]`, `aws_subnet.private[0..1]`, `aws_internet_gateway.this`, `aws_route_table.public`, `aws_route_table.private`, `aws_db_subnet_group.this`.
- Produces `local.tags`: `merge(var.tags, { Project = "northstar", Environment = var.environment, Owner = var.owner, ManagedBy = "terraform" })`. Define it in `network.tf` and use it everywhere. Each resource's tags are `merge(local.tags, { Name = "northstar-${var.environment}-<what>" })`.

- [ ] **Step 1: Write the failing test.** Run blocks and assertions:
  - `two_azs`: `length(aws_subnet.public) == 2`, `length(aws_subnet.private) == 2`, and the subnets' `availability_zone` values equal `var.azs`.
  - `private_has_no_route_out`: `length(aws_route_table.private.route) == 0`, and `aws_route_table.public.route` has exactly one entry with `cidr_block == "0.0.0.0/0"`. (A test cannot assert a resource type is absent, so the grep guard below covers NAT.)
  - `db_subnet_group_uses_private`: `length(aws_db_subnet_group.this.subnet_ids) == 2`.
  - `name_tags`: `aws_vpc.this.tags["Name"] == "northstar-sandbox-vpc"`.
  - Also grep guard in Step 4: `! grep -rn "aws_nat_gateway\|aws_eip" infra/modules/northstar/*.tf`.
- [ ] **Step 2: Run `terraform test`.** Expected: fails because the resources are not declared.
- [ ] **Step 3: Implement `network.tf`.** The public route table has one route, `0.0.0.0/0` to the IGW (an egress route, not an ingress rule). The private route table is declared with no routes, and it is associated with both private subnets.
- [ ] **Step 4: Run `terraform fmt -check -recursive && terraform validate && terraform test`, then the grep guard.** Expected: all tests pass and the grep prints nothing.
- [ ] **Step 5: Commit** `feat(infra): network`.

### Task 3: Security groups

**Files:** Create `infra/modules/northstar/security.tf`, `tests/security.tftest.hcl`.

**Interfaces:**
- Consumes: `aws_vpc.this`, `admin_cidrs`, `local.tags`.
- Produces: `aws_security_group.hosts`, `aws_security_group.db`. Admin rules use `for_each` over every `(cidr, port)` pair from `admin_cidrs` and the ports `[22, 8080, 8081]`. The key is `"${cidr}-${port}"`. Addresses: `aws_vpc_security_group_ingress_rule.admin`, `.db_from_hosts`, `aws_vpc_security_group_egress_rule.hosts_all`.

- [ ] **Step 1: Write the failing test.**
  - `no_rule_open_to_world`: `alltrue([for r in aws_vpc_security_group_ingress_rule.admin : r.cidr_ipv4 != "0.0.0.0/0"])`. Also asserts there is no `cidr_ipv6` set on any ingress rule.
  - `admin_ports`: with `admin_cidrs = ["203.0.113.0/24","198.51.100.0/24"]` there are exactly 6 admin rules, and the set of `from_port` values is `{22, 8080, 8081}`.
  - `db_only_from_hosts`: `aws_vpc_security_group_ingress_rule.db_from_hosts.from_port == 5432`, `to_port == 5432`, and `referenced_security_group_id` is set while `cidr_ipv4` is null.
  - `every_rule_has_description`: `alltrue` over every ingress and egress rule that `description != null && description != ""`.
- [ ] **Step 2: Run `terraform test`.** Expected: fails because the resources are not declared.
- [ ] **Step 3: Implement `security.tf`.** The database SG has no egress rules. The hosts SG has one egress rule for all protocols (`ip_protocol = "-1"`) to `0.0.0.0/0` with a description saying it is for package repos and patching.
- [ ] **Step 4: Run `fmt`, `validate`, `test`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(infra): security groups`.

### Task 4: Assets bucket

**Files:** Create `infra/modules/northstar/storage.tf`, `tests/storage.tftest.hcl`.

**Interfaces:**
- Consumes: `bucket_name`, `bucket_force_destroy`, `local.tags`.
- Produces: `aws_s3_bucket.assets`, plus `aws_s3_bucket_public_access_block.assets`, `aws_s3_bucket_server_side_encryption_configuration.assets`, `aws_s3_bucket_versioning.assets`, `aws_s3_bucket_ownership_controls.assets`.

- [ ] **Step 1: Write the failing test.** Run `bucket_is_closed` with assertions:
  - all four public-access-block attributes are `true`;
  - the encryption rule has `sse_algorithm == "AES256"`;
  - versioning `status == "Enabled"`;
  - ownership `object_ownership == "BucketOwnerEnforced"`;
  - `aws_s3_bucket.assets.bucket == var.bucket_name`;
  - `aws_s3_bucket.assets.force_destroy == false`.
- [ ] **Step 2: Run `terraform test`.** Expected: fails because the resources are not declared.
- [ ] **Step 3: Implement `storage.tf`.**
- [ ] **Step 4: Run `fmt`, `validate`, `test`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(infra): assets bucket`.

### Task 5: Database

**Files:** Create `infra/modules/northstar/database.tf`, `tests/database.tftest.hcl`.

**Interfaces:**
- Consumes: `aws_db_subnet_group.this`, `aws_security_group.db`, `db_deletion_protection`, `db_skip_final_snapshot`, `local.tags`.
- Produces: `aws_db_instance.orders`.

- [ ] **Step 1: Write the failing test.** Run `database_is_private_and_encrypted` asserts:
  - `engine == "postgres"`, `instance_class == "db.t4g.micro"`, `allocated_storage == 20`, `storage_type == "gp3"`;
  - `publicly_accessible == false`, `storage_encrypted == true`, `manage_master_user_password == true`;
  - `backup_retention_period >= 1`, `multi_az == false`;
  - `password == null` and `password_wo == null` (no password in code);
  - `vpc_security_group_ids` contains the DB SG.

  Run `database_defaults_are_safe` (Review Focus 5) asserts `deletion_protection == true`, `skip_final_snapshot == false`, and `final_snapshot_identifier == "northstar-sandbox-orders-final"`. Run `database_overrides_apply` sets `db_deletion_protection = false` and `db_skip_final_snapshot = true`, then asserts the two planned values flip.
- [ ] **Step 2: Run `terraform test`.** Expected: fails because the resource is not declared.
- [ ] **Step 3: Implement `database.tf`.** The `identifier` is `northstar-${var.environment}-orders`, and the database name is `orders`. The master username is `orders_admin`. Set `username` but never `password`.
- [ ] **Step 4: Run `fmt`, `validate`, `test`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(infra): orders database`.

### Task 6: Hosts, outputs and tags sweep

**Files:** Create `infra/modules/northstar/hosts.tf`, `outputs.tf`, `tests/hosts.tftest.hcl`, `tests/tags.tftest.hcl`.

**Interfaces:**
- Consumes: `aws_subnet.public`, `aws_security_group.hosts`, `ami_id`, `instance_type`, `key_name`, `assign_public_ip`.
- Produces: `aws_instance.host[0..1]`, one per public subnet. Outputs: `vpc_id`, `public_subnet_ids`, `private_subnet_ids`, `hosts_sg_id`, `db_sg_id`, `bucket_name`, `bucket_arn`, `db_endpoint` (from `aws_db_instance.orders.endpoint`), `db_master_secret_arn` (from `aws_db_instance.orders.master_user_secret[0].secret_arn`), `host_ids`, `host_private_ips`, `host_public_ips`.

- [ ] **Step 1: Write the failing tests.**
  - `hosts.tftest.hcl`, run `hosts_are_hardened`: `length(aws_instance.host) == 2`; per host `metadata_options[0].http_tokens == "required"`, `root_block_device[0].encrypted == true`, `volume_type == "gp3"`, `volume_size == 8`, `associate_public_ip_address == false` (default); a second run with `assign_public_ip = true` flips it.
  - `tags.tftest.hcl` (Review Focus 4): with no `tags` input, assert the `Project`, `Environment`, `Owner`, `ManagedBy` and `Name` keys exist on `aws_vpc.this`, `aws_subnet.public[0]`, `aws_security_group.hosts`, `aws_s3_bucket.assets`, `aws_db_instance.orders` and `aws_instance.host[0]`. A second run passes `tags = { CostCentre = "x" }` and asserts it is merged.
- [ ] **Step 2: Run `terraform test`.** Expected: fails because the resources are not declared.
- [ ] **Step 3: Implement `hosts.tf` and `outputs.tf`.** Give the instance and root volume `Name = "northstar-${var.environment}-host-<n>"`. Use `volume_tags = local.tags` too.
- [ ] **Step 4: Run `terraform fmt -check -recursive && terraform validate && terraform test`.** Expected: every test file passes, with the total printed as `N passed, 0 failed`.
- [ ] **Step 5: Commit** `feat(infra): hosts and outputs`.

### Task 7: Floci root

**Files:** Create `infra/envs/floci/{versions,variables,main}.tf`, `terraform.tfvars.example`.

**Interfaces:**
- Consumes: the module's inputs and outputs.
- Produces: root variable `admin_cidrs: list(string)` (no default, same validation as the module) and root outputs that pass through `db_endpoint`, `db_master_secret_arn` and `bucket_name`.

- [ ] **Step 1: Write the root.**
  - The `aws` provider uses `region = "us-east-1"`, `access_key = "test"`, `secret_key = "test"`, `skip_credentials_validation`, `skip_metadata_api_check`, `skip_requesting_account_id`, `s3_use_path_style = true`, and an `endpoints` block pointing the services `ec2`, `rds`, `s3`, `secretsmanager` and `sts` at `http://localhost:4566`. Add `default_tags` with the four house tags.
  - The module call passes `azs = ["us-east-1a","us-east-1b"]`, `ami_id = "ami-00000000000000000"`, `bucket_name = "northstar-sandbox-assets-floci"`, `assign_public_ip = true`, `admin_cidrs = var.admin_cidrs`.
  - Set `db_deletion_protection = false` and `db_skip_final_snapshot = true`, with a comment: "Throwaway sandbox, torn down at the end of the day. Production uses the module defaults (true / false)."
  - No `backend` block (local state).
  - `terraform.tfvars.example` has `admin_cidrs = ["203.0.113.0/24"] # replace with your office or home CIDR`.
- [ ] **Step 2: Run `cd infra/envs/floci && terraform init -backend=false && terraform fmt -check && terraform validate`.** Expected: `Success! The configuration is valid.`
- [ ] **Step 3: Run the plan against Floci.** `cp terraform.tfvars.example terraform.tfvars` (git-ignored), then `terraform plan -out tfplan`. Expected: a `Plan: N to add, 0 to change, 0 to destroy` line. If Floci rejects a provider call, record the exact error and change the root only. Never fork the module.
- [ ] **Step 4: Review the plan.** `terraform show -json tfplan > plan.json`, then `python3 <skill-folder>/scripts/plan-review.py plan.json` and, if `conftest` is installed, `conftest test --no-color --policy <skill-folder>/policy plan.json`. Expected: no `BLOCK` lines. A first plan has no delete or replace.
- [ ] **Step 5: Commit** `feat(infra): floci root`. Do not commit `terraform.tfvars`, `tfplan` or `plan.json`.

### Task 8: Sandbox AWS root

**Files:** Create `infra/envs/aws/{versions,variables,main}.tf`, `terraform.tfvars.example`.

**Interfaces:**
- Consumes: the module's inputs and outputs. Produces: root variables `admin_cidrs: list(string)` (no default) and `key_name: string` (default `null`), plus the same pass-through outputs as Task 7.

- [ ] **Step 1: Write the root.**
  - The real `aws` provider uses `region = "us-east-1"` and `default_tags`.
  - It declares `data.aws_availability_zones.available` (state `available`, take the first two), `data.aws_caller_identity.current`, and `data.aws_ssm_parameter` for `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64`.
  - The bucket name is `"northstar-sandbox-assets-${data.aws_caller_identity.current.account_id}"`.
  - The module call sets `assign_public_ip = true`, the two database overrides with the same comment as Task 7, and no backend.
- [ ] **Step 2: Run `cd infra/envs/aws && terraform init -backend=false && terraform fmt -check && terraform validate`.** Expected: `Success! The configuration is valid.`
- [ ] **Step 3: Hand over.** `terraform plan` needs sandbox credentials, which I do not have. Tell the user the exact command and ask them to run it. The pipeline applies it. Do not apply.
- [ ] **Step 4: Commit** `feat(infra): sandbox aws root`.

### Task 9: Final verification and report

**Files:** none changed.

- [ ] **Step 1: Run the full checks.** `terraform fmt -check -recursive infra`, then `terraform validate` and `terraform test` in the module, and `validate` in both roots.
- [ ] **Step 2: Report** per house style section 7 with the quoted `terraform test` counts, the Floci plan summary line, and every `BLOCK` and `REVIEW` line. State what was not checked: real RDS and EC2 behaviour, whether Floci returns `master_user_secret` (the `db_master_secret_arn` output may be empty on Floci), Free-plan restrictions, and the `aws` root plan. Only a sandbox apply, a check of what was created, and a teardown check prove those.
- [ ] **Step 3: Confirm a clean tree** with `git status`: no `tfplan`, `plan.json`, `terraform.tfvars` or `.terraform/` staged.
