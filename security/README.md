# Security gate rules

The pipeline (`.github/workflows/ci.yml`) reads every blocking rule from this folder. A finding is fixed in the
application code. A finding that is accepted instead is written down here, by a person, with a reason, an owner
and a date to look at it again. It is never made to pass by weakening a check in the workflow.

| File | What it decides |
|---|---|
| `zap-rules.tsv` | which dynamic-scan (ZAP) alerts block the release (FAIL) and which are only reported (WARN) |
| `trivyignore` | dependency or image vulnerabilities accepted for now; each with a reason, an owner and an expiry |
| `gitleaks.toml` | the secret-scan rules: gitleaks' defaults plus a rule for Northstar's own key format |
| `gitleaksignore` | secrets accepted after remediation (rotated keys still in history), one fingerprint each, with a reason |

Changes to this folder and to `.github/` need a review from the security owners (`.github/CODEOWNERS`), and the
agent's settings deny it any write here (`.claude/settings.json`).
