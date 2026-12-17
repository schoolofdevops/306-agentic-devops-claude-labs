---
name: terraform-house-style
description: Northstar's house way to write, test and review Terraform for AWS - module layout, tags, closed security groups, private encrypted storage and databases, small hosts, tests with mock providers, and a plan review that says which plan lines must stop a merge. Use when writing, changing, testing or reviewing Terraform, a Terraform module or a terraform plan, or when asked for "infrastructure", "a network", "a bucket", "a database" or "hosts" on AWS.
---

# Terraform, the Northstar way

Terraform that applies is not finished. Finished means: nothing is open to the internet that does not have to be,
everything says who owns it, the data stores survive a mistake, the module has tests that run without a cloud
account, and a person has read the plan. `terraform apply` cannot be undone the way a pod restart can: a replaced
database is a new, empty database. Every rule below exists because a module that skipped it failed a review or
cost money.

## 1. You plan; you never apply

Run `terraform fmt`, `terraform validate`, `terraform test` and `terraform plan`. **Never run `terraform apply`,
`terraform destroy`, `terraform import`, `terraform state rm` or `terraform state mv`**, not even against an
emulator, and never with `-auto-approve`. A person reads the plan, and the pipeline applies it. If a task seems to
need an apply, stop and say so.

## 2. Layout

- A reusable module in `infra/modules/<name>/`: `versions.tf`, `variables.tf`, `main.tf` (or one file per area:
  `network.tf`, `security.tf`, `storage.tf`, `database.tf`, `hosts.tf`), `outputs.tf`, and `tests/`. A module has
  **no provider block and no backend**: the caller decides where it runs.
- One root per place it runs, in `infra/envs/<env>/` (for example `floci` for the local emulator, `aws` for the
  sandbox account): the provider block, the backend, and one call to the module.
- `versions.tf`: `required_version = ">= 1.12"` and `hashicorp/aws` `~> 5.100`.
- Every variable has a `description` and a `type`; inputs with a safe range have a `validation` block.
- No data source in the module that needs a live API (AMI lookups, availability-zone lookups): take those as
  variables, so tests and the emulator work. A root may look them up.

## 3. Tags

- The root's provider sets `default_tags` with `Project = "northstar"`, `Environment`, `Owner` and
  `ManagedBy = "terraform"`. The module also takes a `tags` map and merges it into every taggable resource, so the
  module is tagged even when a caller forgets `default_tags`.
- Every resource that takes tags gets a `Name` tag: `northstar-<env>-<what>`.
- Why: the teardown check, the cost report and the security audit all find resources by these tags. An untagged
  resource is one nobody owns and nobody deletes.

## 4. The house checklist

**Network**
1. A VPC with public and private subnets in **two** availability zones (a database subnet group needs two).
2. **No NAT gateway** (about 33 USD a month each, and the sandbox does not need one). Private subnets have no route
   to the internet.

**Security groups**
3. **No ingress from `0.0.0.0/0` or `::/0`, on any port.** Admin and app access come from `var.admin_cidrs`, a list
   with no default, whose validation refuses `0.0.0.0/0` and `::/0`. The database allows 5432 only from the hosts'
   security group.
4. Rules are separate `aws_vpc_security_group_ingress_rule` / `aws_vpc_security_group_egress_rule` resources, each
   with a `description` that says who needs it.

**Storage**
5. Every S3 bucket has `aws_s3_bucket_public_access_block` with all four settings `true`, server-side encryption,
   versioning, and `BucketOwnerEnforced` ownership.

**Database**
6. RDS PostgreSQL in the private subnets: `publicly_accessible = false`, `storage_encrypted = true`,
   `manage_master_user_password = true` (the password lives in Secrets Manager, never in code, variables or state),
   `backup_retention_period` at least 1, `deletion_protection` and `skip_final_snapshot` from variables whose
   defaults are the safe side (`true` and `false`). Small: `db.t4g.micro`, 20 GB `gp3`.

**Hosts**
7. `t3.micro` or `t4g.micro` (validation refuses anything else), the AMI from a variable, IMDSv2 required
   (`metadata_options { http_tokens = "required" }`), an encrypted `gp3` root volume of 8 GB, and no public address
   unless a variable asks for one.

## 5. Test first

Tests live in `infra/modules/<name>/tests/*.tftest.hcl` and run with `terraform test`, with **`mock_provider "aws"`**
so they need no account, no emulator and no network after `terraform init`. Use `command = plan` and assert on the
planned values. Write each test before the code it checks, run it, and see it fail for the right reason ("resource
not found" or the assertion), then write the code. At least: no security group rule open to the world; the admin
variable refuses `0.0.0.0/0`; every bucket's public access block; the database is private, encrypted and has no
password in code; every host has IMDSv2 and an encrypted root volume; tags on every taggable resource.

A mock provider returns made-up IDs and computed values. A test with mocks proves what your code asks for, not what
AWS does with it; say so when you report.

## 6. Review the plan before anyone merges

Make the plan as JSON and run the review script from this skill's folder:

```bash
terraform plan -out tfplan && terraform show -json tfplan > plan.json
python3 scripts/plan-review.py plan.json                    # the copy in this skill's folder
conftest test --no-color --policy policy plan.json          # the house rules on the plan, when conftest is installed
```

The review prints one line per change. **A `BLOCK` line stops the merge**:

- a **delete or replace of anything that holds data** (`aws_db_instance`, `aws_rds_cluster`, `aws_s3_bucket`,
  `aws_ebs_volume`, `aws_dynamodb_table`, `aws_efs_file_system`, `aws_elasticache_*`). A replaced database is a new,
  empty one. The script names the attribute that forces the replacement (`replace_paths` in the plan JSON);
- a **delete of a resource that is not being replaced**, unless the change says it is meant;
- **ingress opened to the world** (`0.0.0.0/0` or `::/0` written in the plan), or an IAM policy whose `policy` JSON
  has `"Action": "*"`.

`REVIEW` lines (other replacements, security group and IAM changes, and an ingress address that is unknown until
apply) need a person to read them. The script sees only what is written in the plan: a range that is wide but not
the whole internet, a prefix list, an `"iam:*"` wildcard or a policy built somewhere else is at most a REVIEW line. Quote every `BLOCK` and
`REVIEW` line in your report, with the reason, and propose a way that does not need it: a `moved` block for a
renamed address, a new resource next to the old one, or a planned migration with a snapshot. Never "fix" a
`BLOCK` by weakening the rule, and never pass `-target` or `-replace` to hide one.

## 7. Report

Say what you ran and quote the results: `terraform test` (passed and failed counts), the plan summary line
(`Plan: N to add, N to change, N to destroy`), and the review's `BLOCK` and `REVIEW` lines. Say what you did not
check: a mock test and a plan prove the request, not the result; only an apply in a sandbox, a check of what was
created, and a teardown check prove that.
