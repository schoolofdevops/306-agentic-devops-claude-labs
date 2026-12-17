# Northstar AWS infrastructure module: design

Date: 2026-12-17. Status: approved, with two changes (sandbox roots override the database safety variables; local state only). Follows the `terraform-house-style` skill.

## Intent and why

Northstar needs its AWS footprint as one reusable Terraform module: a network, closed security groups, an assets
bucket, a PostgreSQL database for orders-api, and two small hosts.

- The module runs in two places with **no changes between them**: Floci (local emulator, `http://localhost:4566`) and a sandbox AWS account on the Free plan.
- The module's maintainer runs the Floci root on their laptop to check a change before review.
- After a person has read the plan, the pipeline applies the `aws` root to the sandbox account.
- A later project uses the two hosts to practise patching over SSH.

## Goals

- One module, `infra/modules/northstar/`, with no provider block and no backend.
- Two roots, `infra/envs/floci` and `infra/envs/aws`. Each holds the provider and one module call, with local state (no backend block).
- Every house-style checklist item (network, security groups, storage, database, hosts, tags) is met.
- `terraform test` runs with `mock_provider "aws"` and needs no account, no emulator and no network.
- `terraform plan` works against both Floci and the sandbox. The pipeline applies the `aws` root. An apply against Floci is a human's action, not mine.

## Non-goals

- Building `DATABASE_URL`. The module outputs the endpoint and the master-secret ARN, and the deploy step builds the URL.
- Fixing the hardcoded `nsk_live_…` token in `orders-api/src/config.py`. It belongs to the later security pipeline.
- Patching, configuration management, or installing the services on the hosts.
- Load balancers, DNS, NAT, multi-AZ RDS, and a shared (S3) state backend. Both roots keep local state.
- Verifying real-AWS behaviour from this repo. Mock tests and plans prove the request, not the result.

## Anti-goals (a failure even if it applies)

- Any ingress from `0.0.0.0/0` or `::/0`, including "temporarily" for SSH.
- A database password in code, variables or state, or a database reachable from outside the hosts' security group.
- A plan that replaces `aws_db_instance` or `aws_s3_bucket` for a routine change.
- A NAT gateway (about 33 USD a month).
- Root-specific forks of the module to make Floci work.

## Constraints

- Terraform 1.12.2. `required_version = ">= 1.12"` and `hashicorp/aws ~> 5.100`.
- Region `us-east-1`. Tags: `Project=northstar`, `Environment=sandbox`, `Owner=platform-team`, `ManagedBy=terraform`.
  Every taggable resource gets a `Name` tag of `northstar-sandbox-<what>`.
- Floci runs RDS and EC2 in mock mode (records only, no containers) and has no real AMIs.
  The module therefore has no live-API data sources. The AMI is a module variable.
- No NAT means private subnets have no route out. The database needs none.
- The hosts must be reachable on 22, 8080 and 8081 from `admin_cidrs`, so they sit in public subnets with a public address.
- I run `fmt`, `validate`, `test` and `plan` only. Never `apply`, `destroy`, `import` or `state` commands.

## Approaches considered

1. **One flat module, one file per area** (chosen). The house layout, easy to test with one set of plan assertions, and no wiring between modules.
2. Nested sub-modules (network, data, hosts). This adds variable and output plumbing for two hosts and one database, and it breaks the house layout rule. Rejected.
3. One root per environment with copied resources. This is the drift the module exists to prevent. Rejected.

The user said to proceed with the single sensible approach, so approach 1 is chosen on that basis.

## Design

### Module `infra/modules/northstar/`

Files: `versions.tf`, `variables.tf`, `network.tf`, `security.tf`, `storage.tf`, `database.tf`, `hosts.tf`,
`outputs.tf`, `tests/*.tftest.hcl`.

**Inputs** (all have `type` and `description`)

| Variable | Notes |
|---|---|
| `environment`, `owner` | Feed the `Name` tags and the module's own tags. |
| `tags` | Map, merged into every taggable resource. |
| `azs` | Exactly two AZ names, passed in. No lookup in the module. |
| `vpc_cidr` | Plus two public and two private subnet CIDRs, with defaults. |
| `admin_cidrs` | **No default.** Validation rejects `0.0.0.0/0`, `::/0` and an empty list. |
| `bucket_name` | The caller supplies it, because bucket names are global. |
| `ami_id` | Must match `ami-…`. |
| `instance_type` | `t3.micro` or `t4g.micro` only. |
| `host_count` | Fixed at two. |
| `key_name` | Optional, default `null`. For SSH. |
| `assign_public_ip` | Default `false`. |
| `db_deletion_protection` | Default `true`. |
| `db_skip_final_snapshot` | Default `false`. |
| `bucket_force_destroy` | Default `false`. |

**Network**
- One VPC, two public subnets and two private subnets across the two AZs, and an internet gateway.
- The public route table sends `0.0.0.0/0` to the IGW. That is an egress route, not an ingress rule.
- The private route table has **no** default route.
- A database subnet group uses the private subnets.

**Security groups** (separate `aws_vpc_security_group_ingress_rule` / `egress_rule` resources, each with a description)
- Hosts SG: ingress 22, 8080 and 8081, one rule per CIDR and port, from `admin_cidrs` only. Egress is all, for package repos and patching.
- Database SG: ingress 5432 from the hosts SG only. No egress rules.

**Storage**
- One assets bucket with `aws_s3_bucket_public_access_block` (all four settings `true`), SSE-S3 (AES256) encryption, versioning, and `BucketOwnerEnforced` ownership.

**Database**
- `aws_db_instance`, PostgreSQL, `db.t4g.micro`, 20 GB `gp3`, in the private subnet group.
- `publicly_accessible = false`, `storage_encrypted = true`, `manage_master_user_password = true`, `backup_retention_period = 1`.
- `deletion_protection` and `skip_final_snapshot` come from variables.
- A `final_snapshot_identifier` is set so that `skip_final_snapshot = false` is valid.
- Single-AZ.

**Hosts**
- Two `aws_instance` resources, with `ami_id` from the variable, in the public subnets (one per AZ).
- IMDSv2 required, an 8 GB encrypted `gp3` root volume, and `associate_public_ip_address = var.assign_public_ip`.

**Outputs**
- `vpc_id` and the subnet IDs.
- `hosts_sg_id` and `db_sg_id`.
- `bucket_name` and `bucket_arn`.
- `db_endpoint` and `db_master_secret_arn`.
- `host_ids`, `host_private_ips` and `host_public_ips`.

### Roots

Both roots declare the provider (region `us-east-1`, `default_tags`) and one module call. Neither declares a backend.

- `infra/envs/floci`: the endpoints block for `localhost:4566`, dummy credentials, the `skip_*` validation flags, `s3_use_path_style`, a fixed placeholder AMI ID, fixed AZ names, a fixed bucket name, and `assign_public_ip = true`. State is local.
- `infra/envs/aws`: real provider. It looks up Amazon Linux 2023 (`data.aws_ami`) and the AZs, derives a unique bucket name, and sets `assign_public_ip = true` so the hosts are reachable for SSH. **State is local** (approved change 2): no S3 backend for now, and a shared backend is a later change.
- **Both roots are throwaway sandboxes, torn down at the end of the day** (approved change 1). Both set `db_deletion_protection = false` and `db_skip_final_snapshot = true`, each with a comment saying why. The module's defaults stay `true` and `false`. Production will call the module with the defaults.
- `admin_cidrs` is a required variable in both roots. A `terraform.tfvars.example` shows the shape and no real CIDRs are committed.

### Tests (`tests/*.tftest.hcl`, `mock_provider "aws"`, `command = plan`, written before the code they check)

1. No security group rule has `0.0.0.0/0` or `::/0`.
2. `admin_cidrs` refuses `0.0.0.0/0`, `::/0` and an empty list, via `expect_failures`.
3. The ports are right: 22, 8080 and 8081 from `admin_cidrs` only, and 5432 from the hosts SG only.
4. Every bucket has the public access block, encryption, versioning and ownership controls.
5. The database is private, encrypted, uses the managed password, and has no `password` attribute set.
6. Each host has IMDSv2, an encrypted `gp3` root volume, and an accepted instance type.
   A disallowed instance type is refused.
7. There is no NAT gateway, and the private route table has no `0.0.0.0/0` route.
8. Tags: `Name` and the merged module tags are present on every taggable resource.

### Verification and reporting

I run `terraform fmt -check`, `validate`, `test` and `plan` for each root. The Floci plan also runs.
For the `aws` root, `plan` needs sandbox credentials, so it is the user's or the pipeline's to run.
The plan then goes through `plan-review.py` and `conftest` if installed. I quote the pass and fail counts, the `Plan:` line, and any `BLOCK` or `REVIEW` lines.
I state what was not checked: real RDS, EC2 and Free-plan behaviour. Only a sandbox apply, a check of what was created, and a teardown check prove that.

## Decisions I made (your call to overrule)

- Hosts are in public subnets, with `assign_public_ip = true` set in both roots. The module default stays `false`.
- Egress on the hosts is open, because patching needs package repos. Egress is not ingress, so the checklist holds.
- `key_name` is optional. SSH needs a key pair that exists in the account, so the aws root takes the name from a variable.
- `host_count` is fixed at two. I did not make it variable.
- Teardown of the sandbox roots needs no flip for the database, because the roots set `db_deletion_protection = false` and `db_skip_final_snapshot = true`. A non-empty bucket still needs `bucket_force_destroy = true`, which the roots leave at the default `false`.

## Left to the builder

- Resource names inside the module, and how the file split is arranged inside each area.
- Exact subnet CIDRs and the default `vpc_cidr`.
- Which parts of the Floci provider config fail on `1.12.2` and how to adjust them.
- Whether the Free plan blocks anything in this module. If it does, we find out at the first sandbox plan or apply, not from this repo.

## Open risks

- Floci's mock RDS may not return a `master_user_secret` block. A test or plan could pass while the output is empty on Floci.
- Free plan restrictions on RDS or EC2 are unverified from here.
