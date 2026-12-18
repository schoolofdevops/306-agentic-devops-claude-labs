# Savings proposal, 2026-W51

Read-only weekly FinOps audit of Northstar's AWS account, 2026-12-18. Four checks ran with no errors: 5 volumes, 2 Elastic IPs, 3 running instances (CPU sizing) and 3 instances for tags. Findings: one idle 200 GB volume (reports-scratch-old), one unattached Elastic IP (spare-ip), one oversized instance (reports-1, m7i.xlarge at 9.3% max CPU over 14 days, next size down m7i.large) and one instance with no owner, cost-center or environment tags (batch-1). Total monthly saving from the billing export and rates: 92.18 USD (16.00 + 3.60 + 72.58). batch-1's 14.98 USD/month is not counted as a saving. Excluded on purpose: vol-f3780ad515f0bb369 (release-2026-11-source) is tagged keep-until 2027-01-31, so it is kept and not a finding. No change was made to the account.

## Findings

### idle_volume: vol-cb53a11fe2630918d (reports-scratch-old)

- Seen: 200 GB gp3 volume in us-east-1a, State=available, attached to nothing, no keep-until tag. Tags: owner=platform-team, cost-center=cc-100, environment=sandbox. Script price: 16.00 USD/month.
- Proposed: Have platform-team confirm the data is not needed, take a snapshot if anyone wants it kept, then delete the volume (remove it from Terraform if it is managed there).
- Risk: Deleting the volume destroys its data for good; the snapshot is the only recovery path. Check with platform-team first, because the name suggests scratch data that someone may still read.

### idle_address: eipalloc-3674f1b53cacbe5cc (spare-ip)

- Seen: Elastic IP 203.0.113.1 (Domain vpc) with no AssociationId, so it is attached to nothing. Tags: owner=platform-team, cost-center=cc-100, environment=sandbox. Script price: 3.60 USD/month.
- Proposed: Have platform-team confirm no DNS record, allowlist or config points at 203.0.113.1, then release the allocation (remove it from Terraform if it is managed there).
- Risk: Releasing the address returns it to AWS and it cannot be reclaimed, so you may not get 203.0.113.1 back. Check DNS and third-party allowlists with the owner first.

### oversized: i-b6da26edacd30617a (reports-1)

- Seen: m7i.xlarge, running. Daily CPU maximum over the last 14 days is 9.3%, below 20% on every day with 15 days of data. Verdict: oversized. Tags: owner=platform-team, cost-center=cc-100, environment=sandbox. Attached volume vol-3a2aae18860e97d39 (gp2, 8 GB, untagged).
- Proposed: Resize from m7i.xlarge to m7i.large (next size down), in Terraform if the instance is managed there. Script saving: 72.58 USD/month.
- Risk: Halving the vCPUs and memory will hurt any job that needs the peak CPU, for example a monthly batch run that the 14-day window did not cover. Ask platform-team whether reports-1 runs any periodic job, and plan the resize in a window where a stop/start is acceptable.

### missing_tags: i-f0df84c406ef0a03c (batch-1)

- Seen: t3.small, running. Only the Name tag is set; owner, cost-center and environment are all missing, so its cost cannot be assigned to a team. Attached volume vol-893ecce58487e70be (gp2, 8 GB, untagged). Script cost: 14.98 USD/month (not a saving).
- Proposed: Find the team that owns batch-1 and add owner, cost-center and environment tags, in Terraform if it is managed there.
- Risk: Low: adding tags does not change the instance. Confirm the owner and cost-center values with the team instead of guessing them, because wrong values would move its cost to the wrong budget.

## The arithmetic (from savings.py)

| resource | change | now (USD/month) | after | saving | arithmetic |
|---|---|---|---|---|---|
| vol-cb53a11fe2630918d | idle volume: delete it | 16.00 | 0.00 | 16.00 | 200 GB-Mo x 0.08 = 16.00 |
| eipalloc-3674f1b53cacbe5cc | unattached address: release it | 3.60 | 0.00 | 3.60 | 720 Hrs x 0.005 = 3.60 |
| i-b6da26edacd30617a | rightsize m7i.xlarge to m7i.large | 145.15 | 72.58 | 72.58 | 720 h x 0.2016 = 145.15; 720 h x 0.1008 = 72.58 |

Total saving: 92.18 USD a month
No owner tag: i-f0df84c406ef0a03c costs 14.98 USD a month (not a saving; find its owner)
