# Savings proposal, 2026-W51

Read-only cost audit of Northstar's AWS account, priced from cost/export-2026-11.csv via savings.py. All four checks ran without error. Proposed monthly saving: 96.18 USD (two idle volumes, one unattached Elastic IP, one rightsizing). Caveats: vol-f3780ad515f0bb369 carries keep-until=2027-01-31, so its 4.00 USD is not realisable before that date unless the owner releases it. The rightsizing of reports-1 rests on CPU only and should be checked against memory and month-end workloads before applying. batch-1 (i-f0df84c406ef0a03c) has no owner, cost-center or environment tags; its 14.98 USD/month is unattributed and is not counted as a saving. Two attached root volumes (vol-3a2aae18860e97d39, vol-76e091e68a43d56b3) and vol-893ecce58487e70be also carry no tags; the missing_tags check covers instances only, so they are not listed as findings. No change was made to the account.

## Findings

### idle_volume: vol-cb53a11fe2630918d (reports-scratch-old)

- Seen: gp3, 200 GB, State available (attached to nothing), created 2026-12-18. Tags: owner=platform-team, cost-center=cc-100, environment=sandbox. Priced at 16.00 USD/month.
- Proposed: Have platform-team confirm the scratch data is disposable. If it is, take a snapshot if they want a fallback, then delete the volume through the normal change process (Terraform if it is managed there).
- Risk: Deleting the volume destroys its data with no recovery unless a snapshot exists. Confirm with the owner (platform-team) before deletion.

### idle_volume: vol-f3780ad515f0bb369 (release-2026-11-source)

- Seen: gp3, 50 GB, State available (attached to nothing). Tags: keep-until=2027-01-31, owner=platform-team, cost-center=cc-100, environment=sandbox. Priced at 4.00 USD/month.
- Proposed: Do not delete before the keep-until date (2027-01-31) unless the owner releases it. After that date, if platform-team confirms it is no longer needed, delete it through the normal change process.
- Risk: The volume is named as release source material and carries an explicit keep-until tag. Deleting it early could lose the November release source. The saving is small and only real after 2027-01-31.

### idle_address: eipalloc-3674f1b53cacbe5cc (spare-ip)

- Seen: Elastic IP 203.0.113.1, VPC domain, no AssociationId (not attached to any instance or interface). Tags: owner=platform-team, cost-center=cc-100, environment=sandbox. Priced at 3.60 USD/month (720 h x 0.005).
- Proposed: Confirm with platform-team that the address is not reserved for a planned cutover, then release it (Terraform if managed there).
- Risk: Releasing the address returns it to AWS; it cannot be guaranteed back. Check that no DNS record, firewall allowlist or partner config points at 203.0.113.1 before releasing.

### oversized: i-b6da26edacd30617a (reports-1)

- Seen: m7i.xlarge (4 vCPU, 16 GiB). Daily CPU maximum over the last 15 days of data is 9.3%, below the 20% threshold on every day. Script verdict: oversized; next size down is m7i.large. Priced at 145.15 USD/month now, 72.58 USD/month after the change.
- Proposed: Resize the instance to m7i.large in Terraform (or stop, change type, start in a maintenance window if it is not managed there). Check memory use before applying, since this check looked at CPU only.
- Risk: CPU is the only metric checked. The instance may need its memory for reports, or may need CPU once a month for a batch run, which a 14-day maximum can miss. Ask the owner (platform-team) about month-end workloads and check memory utilisation first. Resizing requires a stop and start, so the reports job will be down for that window.

### missing_tags: i-f0df84c406ef0a03c (batch-1)

- Seen: t3.small, running. Has only the Name tag. Missing owner, cost-center and environment. Its cost of 14.98 USD/month cannot be assigned to a team. This is a cost attribution gap, not a saving.
- Proposed: Find who launched batch-1 and add owner, cost-center and environment tags. If it is Terraform-managed, add the tags in code so they apply consistently.
- Risk: Tagging is a metadata-only change and does not restart the instance. The risk is misattributing cost to the wrong team if the tag values are guessed; confirm the values with the owner.

## The arithmetic (from savings.py)

| resource | change | now (USD/month) | after | saving | arithmetic |
|---|---|---|---|---|---|
| vol-cb53a11fe2630918d | idle volume: delete it | 16.00 | 0.00 | 16.00 | 200 GB-Mo x 0.08 = 16.00 |
| vol-f3780ad515f0bb369 | idle volume: delete it | 4.00 | 0.00 | 4.00 | 50 GB-Mo x 0.08 = 4.00 |
| eipalloc-3674f1b53cacbe5cc | unattached address: release it | 3.60 | 0.00 | 3.60 | 720 Hrs x 0.005 = 3.60 |
| i-b6da26edacd30617a | rightsize m7i.xlarge to m7i.large | 145.15 | 72.58 | 72.58 | 720 h x 0.2016 = 145.15; 720 h x 0.1008 = 72.58 |

Total saving: 96.18 USD a month
No owner tag: i-f0df84c406ef0a03c costs 14.98 USD a month (not a saving; find its owner)
