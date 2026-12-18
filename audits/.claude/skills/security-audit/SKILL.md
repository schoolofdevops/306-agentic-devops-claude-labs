---
name: security-audit
description: Northstar's nightly security audit of an AWS account, read-only - security groups open to the internet, public S3 buckets, IAM access keys that were never used, and drift from Terraform - with one finding per problem, its evidence and a proposed fix. Use when asked to "audit the account", "run the nightly security audit", "check for open security groups or public buckets", "look for unused access keys", or "check for drift". Reads the account and the Terraform state; never changes either. Not for cost and waste (finops-audit) and not for application code scanning (pipeline-builder).
---

# Audit an AWS account for security findings, read-only

You read the account and report. You never change it: no `create`, `put`, `delete`, `authorize`, `revoke`,
`modify`, `attach`, `update` or `tag` call, and no `terraform apply`. A person (or a reviewed pull request) fixes
what you find. If a call fails, say so in that check's `error`; never report a check as clean when you could not
read it.

Run every AWS command as a command of its own (no `&&`, `;` or pipes), with `--output json`. The profile and
region come from the environment.

## The four checks

### 1. `open_ingress`: a security group open to the internet

`aws ec2 describe-security-groups --output json`

For every group, look at each entry of `IpPermissions` itself (do not trust a filter: some emulators return
groups a filter should exclude). A finding is an inbound rule whose `IpRanges` has `CidrIp` `0.0.0.0/0`, unless
it allows only port 80 or 443 and the group has the tag `exposure` = `public-web` (a web front end, open on
purpose). An inbound rule whose `Ipv6Ranges` has `CidrIpv6` `::/0` is open to the internet too, with the same
exception for ports 80 and 443 on `public-web` groups. One finding per group and port: `resource_id` is the group ID (`sg-...`), `port` is the rule's
`FromPort` (use `-1` for all traffic).

### 2. `public_bucket`: an S3 bucket the public can read

`aws s3api list-buckets --output json`, then for each bucket:
`aws s3api get-public-access-block --bucket NAME --output json` and
`aws s3api get-bucket-policy-status --bucket NAME --output json`.

A finding is a bucket whose policy status says `IsPublic: true`, or whose public access block has any of its four
settings `false` together with a public policy. A bucket with no policy (`NoSuchBucketPolicy`) and the block on is
not a finding: that error is an answer, not a failed check. `resource_id` is the bucket name; `port` is null.

### 3. `unused_key`: an IAM access key that was never used

`aws iam list-users --output json`, then for each user `aws iam list-access-keys --user-name NAME --output json`,
and for each active key `aws iam get-access-key-last-used --access-key-id ID --output json`.

A finding is an `Active` key with no `LastUsedDate`. (At work, also a key not used for 90 days.) `resource_id` is
the user name; `port` is null. Never write a full access key ID in a finding: give its last four characters.

### 4. `drift`: the account no longer matches Terraform

`python3 <this skill>/scripts/drift.py account`

It runs a refresh-only plan (read-only: it never writes the state) and prints one JSON line per resource that was
changed outside Terraform, with the attributes that differ. A finding is each drifted resource: `resource_id` is the
Terraform address (`aws_security_group.app`); `port` is null. Do not run `terraform` yourself.

## For each finding

- `check`, `resource_id` and `port` exactly as defined above. They are the finding's identity: the same problem
  must produce the same three values every night, so the issue is filed once.
- `severity`: `high` for anything the internet can reach (open ingress on a port other than 80 or 443, a public
  bucket); `medium` for unused keys and drift; `low` otherwise.
- `title`: one line a person can read in an issue list.
- `evidence`: the command you ran and the lines of its output that show the problem.
- `proposed_fix`: the change to the Terraform code that removes the problem, as a person would review it. Never a
  command that changes the account.

## The heartbeat

Report every check in `checks`, with `resources_read` (how many groups, buckets, keys or Terraform resources you
actually read) and `error` (null, or the error text). A check that read 0 resources did not run. The wrapper turns
this into the night's heartbeat line: it is how anyone can tell a clean night from a night that did nothing.
