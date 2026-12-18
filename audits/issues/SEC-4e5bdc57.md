---
id: SEC-4e5bdc57
check: unused_key
resource: ci-legacy
port: 
severity: medium
status: open
first_seen: 2026-12-18T100132Z
last_seen: 2026-12-18T101058Z
nights_seen: 4
---
# IAM user ci-legacy has an active access key (ending E0RT) that has never been used

## Evidence

```text
aws iam list-access-keys --user-name ci-legacy: Status Active, key ID ending E0RT. aws iam get-access-key-last-used (same key): AccessKeyLastUsed has no LastUsedDate; ServiceName N/A, Region N/A.
```

## Proposed fix

Confirm with the owner that ci-legacy is unused. Then remove the aws_iam_access_key resource (and the aws_iam_user if nothing else needs it) from the Terraform code in account/ through a reviewed PR, so the key is destroyed on apply. Until then, rotating or deactivating the key is a person's call.
