One agent: 0.1847 USD
Team: 0.72 USD
Decision: One agent. This incident is a single causal chain (0.5.0 leaks memory and gets OOMKilled), the one-agent session got there at about a quarter of the team's cost, and I found nothing in the usage data showing the team reached a different answer. I did not compare the two sessions' output quality.

One agent. This incident is a single causal chain (0.5.0 leaks memory and gets OOMKilled), the one-agent session got there at about a quarter of the team's cost, and I found nothing in the usage data showing the team reached a different answer. I did not compare the two sessions' output quality.

1. Customer impact (sources: ~/m14-team/incident/evidence/E10-stock-read-rate.txt, E11, E05, E13):
- Stock reads fell from about 12.5/s to 0 between 05:33:01Z and 05:36:31Z, with dips at 05:32:31Z and 05:36:31Z to 05:37:01Z. My rough estimate of the shortfall against the 12.5/s baseline is about 3,900 reads. These reads never reached inventory-api.
- E11 shows no 5xx share outside that gap, and NaN (no traffic) from 05:33 to 05:36. So no failed reads were counted; the impact is missing reads, which the metrics cannot attribute to a cause.
- Restarts: one OOMKill (exit 137) on inventory-api-6f774788d8-k2xmb at 05:48:09Z. The other three 0.5.0 pods and orders-api have 0 restarts.

2. Fix costs (E17 shows limits of 64Mi on all four pods; E04 shows the previous ReplicaSet 7bf948b7cc is version 0.2.0):
- Raise the limit to 128Mi on 4 pods: the limit total goes from 256Mi to 512Mi, a +256Mi (0.25 GiB) ceiling. No unit price is given, so no USD figure. It does not stop the leak: E18 shows 0.5.0 growing about 10 MiB/min (18.9Mi at 05:43:31Z to 66.4Mi at 05:48:01Z), so a 128Mi limit would be hit roughly 10 minutes after each pod starts. This is a delay, not a fix.
- Roll back to 0.2.0: no added memory. The 0.2.0 pods stayed flat at 15-19Mi, so 4 pods use about 76Mi against 256Mi of limits today. The cost change is negative (less memory), plus one rollout.

3. Investigation cost (source: ~/m14-team/incident/usage.txt; USD from /cost as you supplied):
- One-agent session 886e1b4a: 4 requests (sonnet), 173,801 input + 3,425 output = 177,226 tokens, 0.1847 USD.
- Team session 6ca6d9e6: 27 requests, 683,044 input + 18,398 output = 701,442 tokens, 0.72 USD. Per agent: main (sonnet) 9 requests, 394,796 in / 4,514 out; investigators (sonnet, three rows) 14 requests, 239,839 in / 11,630 out; reviewer (opus) 4 requests, 48,409 in / 2,254 out.
- Team to one-agent ratio: 0.72 / 0.1847 = 3.9x in USD, and 3.96x in tokens.

4. Recommendation: one agent for an incident like this, because the diagnosis is one sequential chain and the team cost about 3.9x as much.
