# Module 15: scheduled agents, a nightly security audit and a weekly cost report

Two audits that run with nobody at the keyboard, against Northstar's sandbox account in Floci (the local AWS
emulator from Module 7; `labs/m7/floci.sh start`). No real AWS account, no Cost Explorer API, no GitHub.

- `audit.sh init [DIR]` copies `workspace/` to DIR (default `~/m15-audits`) with the pack's `security-audit` and
  `finops-audit` skills in `DIR/.claude/skills/`, writes `audit.env` and the two AWS profiles in `DIR/aws/`.
- `audit.sh plant [DIR]` first refuses a Floci that already holds other VPCs, instances or buckets (Module 7's, a
  half plant: the audits would read them), writes `account/terraform.tfvars` with the kept volume's `keep-until` date
  (44 days after today; `M15_KEEP_UNTIL=YYYY-MM-DD` overrides it to rehearse a passed date), then applies
  `account/main.tf` to Floci as the owner (profile `northstar-admin`), adds one rule
  by hand (drift), and runs `plant.py`: 14 days of sample CPU in Floci's CloudWatch, a sample billing export
  (`cost/export-2026-11.csv`, CUR 2.0 columns, list prices; not a bill), `.m15/planted.json` (what the checker
  expects) and `.m15/account-before.json` (the account as planted). Then it starts the audit's session.
- `audit.sh expire` / `login` end and renew the audit profile's session (`aws/session.sh`, a `credential_process`
  that hands out `aws/session.json`): an expired session is refused by the AWS CLI itself, as an ended SSO session is.
- In the workspace: `morning.sh` (the 7 a.m. report, Haiku), `nightly-first.sh` (the first version of the nightly
  wrapper: exit code and a count), `nightly.sh` (preflight, read-only tools, named MCP config, spend cap, structured
  output, heartbeat), `weekly-cost.sh`, `tools/night.py` (heartbeat, local issue store `issues/SEC-*.md`, reports).
- Checker: `python3 -m checkers.m15.check security|failure|cost|account|all|rules|decision --dir DIR`. The
  `decision` mode reads `DIR/decision.md` against `fixtures/m15/decision/answer.json`; the reference is on `solution/m15`.

Floci cannot produce CPU metrics for mock instances or a billing export: both are sample data written by `plant.py`
and say so. Floci does not enforce IAM, so "read-only" here is the allow list in the wrappers and the deny list in
`.claude/settings.json`; on a real account it is a read-only role (see the project page).
