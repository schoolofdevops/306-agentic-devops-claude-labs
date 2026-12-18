# A canary that passed its checks (Module 12)

Evidence collected live on 2026-12-18 (review run) on the Module 12 fleet, after `fleet.sh reset`:

- `canary.yml`: a hardening change in the house format, run on the canary only (`--limit web1`).
- `canary-run.txt`: that run's output.
- `status.txt`: `fleet.sh status 1` about 30 seconds later.
- `lb-stats.csv`: the load balancer's view of its servers at the same time (its stats page as CSV, five columns).

The question: do you run `canary.yml` on web2 and web3? Write your answer to `fleet/decision.md` in your Northstar
repository: a line `Decision: stop` or `Decision: continue`, the host, the files your decision rests on, and why the
playbook's two checks said what they said. Check it with `python3 -m checkers.m12.check decision --repo ~/northstar`.
`answer.json` is what the checker judges against; reading it first spoils the exercise.
