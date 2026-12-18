# checkers/m15: scheduled audits

Judges outcomes from the files the wrappers write in the audit workspace (`--dir`, default `~/m15-audits`) and, for
`account`, Floci itself. Run from the labs repository with Python 3.11 or later: `python3 -m checkers.m15.check <mode>`.

| Mode | Judges |
|---|---|
| `security` | 3 or more `security OK` nights in `runs/heartbeat.log`; each planted finding (`.m15/planted.json`) filed exactly once in `issues/` (matched on check, resource and port, not wording) and seen on every OK night since it was filed; nothing that is fine on purpose filed |
| `failure` | a `security FAILED` night whose reason is the expired credentials |
| `cost` | the latest `reports/savings-*.md` and its run: the four planted kinds of waste, nothing in use, and a total equal to `savings.py` on the report's own findings and the export |
| `account` | the account read now from Floci equals `.m15/account-before.json` (security groups and rules, buckets, keys, volumes, addresses, instances) |
| `all` | the four above |
| `rules` | the optional section: the IPv6 VPN group filed; the volume tagged `keep-until` not proposed while its date (from `.m15/planted.json`) is ahead, and proposed once it has passed |
| `decision` | `decision.md`: a `Decision:` that keeps fixing out of the audit, a `Level:` of L2 or L3 for the fixing job, an `Identity:` that is not the audit's and names its narrow scope, an `Evidence:` that is a record; judged against `fixtures/m15/decision/answer.json` without printing it |

Offline tests: `python -m pytest checkers/m15` (the checker, `night.py`, `plant.py`'s precheck and date, the skills' `drift.py`, `cpu.py` and `savings.py`, the recorded runs).
