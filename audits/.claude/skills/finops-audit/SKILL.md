---
name: finops-audit
description: Northstar's weekly waste-and-savings audit of an AWS account, read-only - unattached volumes, unattached Elastic IP addresses, oversized instances and instances with no owner tags - with every dollar figure computed by a script from a saved billing export, never estimated. Use when asked for "the weekly cost report", "where are we wasting money", "find idle resources", "rightsizing", or "a savings proposal". Reads the account, CloudWatch and the export; changes nothing. Not for security findings (security-audit).
---

# Find waste and propose savings, with the arithmetic shown

You read the account and write a proposal. You never change the account: no `delete`, `release`, `modify`,
`stop`, `terminate`, `create` or `tag` call. Tom (the founder) and the resource's owner decide; a person makes the
change. If a call fails, say so in that check's `error`; never report a check as clean when you could not read it.

Run every AWS command as a command of its own (no `&&`, `;` or pipes), with `--output json`.

## The four checks

1. **`idle_volume`**: `aws ec2 describe-volumes --output json`. A volume whose `State` is `available` (attached
   to nothing). A volume tagged `keep-until` with a date after today is kept on purpose, not idle: name it with
   its date in the summary, and do not report it as a finding or pass it to `savings.py`.
2. **`idle_address`**: `aws ec2 describe-addresses --output json`. An address with no `AssociationId`. Every public
   IPv4 address costs money by the hour, attached or not, so an unattached one is pure waste.
3. **`oversized`**: `aws ec2 describe-instances --output json` for the running instances, then for each one the
   daily CPU maximum for the last 14 days, from one script that keeps every number next to its instance:
   `python3 <this skill>/scripts/cpu.py`. It prints one line per running instance with its 14-day maximum and a
   verdict. A line with `"verdict": "oversized"` (under 20% on every day, at least 7 days of data) is a finding:
   propose its `next_size_down`. "not enough data" is not a finding. Do not query CloudWatch yourself: matching
   metric answers to instances by hand is where a reader slips.
4. **`missing_tags`**: every instance must carry the tags `owner`, `cost-center` and `environment`. An instance
   missing any of them is a finding (its cost cannot be given to a team).

## The money: only from the script

Never compute, estimate or round a dollar figure yourself. Run, as one command:

```
python3 <this skill>/scripts/savings.py --export cost/export-2026-11.csv --idle-volume VOL_ID --idle-address ALLOC_ID --rightsize INSTANCE_ID=TARGET_TYPE --untagged INSTANCE_ID
```

with one flag per finding (repeat a flag for several resources). It prices each line from the export and
`rates.csv` and prints a table with the arithmetic and the total. Copy its output into `savings_table` unchanged,
and its total into `total_monthly_usd` exactly as printed. If the script refuses a resource, report the finding
without a saving and say why.

## For each finding

- `category` (one of the four checks) and `resource_id` (the volume, allocation or instance ID): its identity.
- `name`: the resource's `Name` tag, if it has one.
- `detail`: what you saw (size and type, the CPU maximum over the 14 days, the missing tags).
- `recommendation`: the change a person would make (in Terraform where the resource is managed there).
- `risk`: what could go wrong if they make it (data on the volume, a DNS record that points at the address, a
  batch job that needs the CPU once a month) and what to check with the owner first.

## The heartbeat

Report every check in `checks`, with `resources_read` (volumes, addresses or instances you actually read) and
`error`. A check that read 0 resources did not run.
