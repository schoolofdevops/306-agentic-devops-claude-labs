# Security gate rules

The pipeline reads its blocking rules from this folder and from `.trivyignore`. An accepted finding is written
down here with a reason, an owner and an expiry date; it is never fixed by weakening a check in the workflow.

| File | What it decides |
|---|---|
| `zap-rules.tsv` | which DAST findings block (FAIL) and which are reported (WARN) |
| `../.trivyignore` | dependency or image vulnerabilities accepted for now, each with a reason and an expiry |

Changes to this folder, `.trivyignore` and `.github/` need a review from the security owners.
