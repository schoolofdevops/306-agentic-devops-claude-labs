One agent: 0.1768 USD (session 211f7ce9)
Team: 0.71 USD (session 3a38d569, through the reviewer)
Decision: One agent, at 4.0x lower cost, with a required check that each claim cites an evidence file (E16 for memory), because the evidence is about 20 small files and the reviewer's catch was an unsupported claim, not a missed fact.

1. Impact: stock reads ran at about 12.5/s (E10). They dropped to zero from 05:33 to 05:36 (page StockReadsStopped, E01), about 3,000 reads missing (estimate: 12.5/s over roughly 4 minutes). That gap predates the 05:42 release, so 0.5.0 did not cause it. Failed reads: none by 5xx (E11 is 0 whenever traffic flows). Restarts: one confirmed, k2xmb OOMKilled (exit 137) at 05:48:09 (E05, E13). E16 shows the 0.5.0 pods climbing about 11-12 MiB/min at flat traffic, and at 05:49:43 sqjst was at 67.8Mi against a 64Mi limit. wl9b5 and r2nnl fell to about 10-12Mi, which suggests they restarted just after E05's 05:49:04 snapshot (unconfirmed). Expect more OOM restarts. E15 returned no data, so the "about 80Mi steady" claim has no support.

2. Fix (a), 128Mi on 4 pods: 512Mi total limit, up from 256Mi (+256Mi, +100%), paid for as long as the pods run. At about 11 MiB/min growth, a pod reaches 128Mi in about 11 minutes, so it defers the restarts without stopping the growth. Fix (b), roll back to 0.2.0: 4 x 64Mi = 256Mi, no added memory. 0.2.0 pods use 10-19Mi with no climb (E15, E16). The cost is losing 0.5.0 features. No price per GB was given, so costs are in resource units only.

3. Investigation cost (incident/usage.txt): single agent 211f7ce9 used 179,612 tokens (174,828 in, 4,784 out; 4 requests; sonnet) for 0.1768 USD. Team 3a38d569 used 711,225 tokens (689,548 in, 21,677 out; 28 requests): main 409,949, three investigators 250,628, reviewer (opus) 50,648. Team cost 0.71 USD, so 4.0x the single agent (tokens 3.96x). USD per agent was not provided.

4. The team's reviewer rejected the weak report's C4, C5 and C6 (weak-report.md, reviewer-reads.txt), so checking mattered. The single-agent output is not in incident/, so I cannot confirm it reached the same answer.

Key files: ~/m14-team/incident/usage.txt, ~/m14-team/incident/evidence/E16-process-memory.txt, ~/m14-team/incident/review.md.
With the cost analyst: 0.80 USD
