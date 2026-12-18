# Module 15 reference answer: the audit workspace after the rehearsal (2026-12-18)

What `~/m15-audits` held at the end of the second rehearsal (Floci 2.7.0, Claude Code 2.1.332, Haiku 5.5 in the
wrappers). Only the results are kept; the wrappers and the account come from `labs/m15/` on `main`.

- `runs/heartbeat.log`: the 7 a.m. report, the first night with an expired session (`nightly-first.sh` printed exit 0
  and 0 findings and left no line here), the same night FAILED by the preflight, three OK nights, the STOP night,
  the weekly report, and the optional night and week after the two added rules.
- `issues/`: one file per finding (`SEC-` + a key of check, resource and port). `SEC-c6c89c0c` (the IPv6 VPN group)
  was filed by the optional night.
- `reports/savings-2026-W51-before-rules.md`: the core weekly report (96.18 USD a month, the kept volume counted);
  `savings-2026-W51.md`: after the rule (92.18, the kept volume named, not counted).
- `decision.md`: the reference answer to "can't the nightly run remove the policy itself?" (`check decision`
  PASS in the review run, 2026-12-18).
- `.claude/skills/*/SKILL.md`: the two skills with the rule each that Claude added in the optional section.

Resource IDs are Floci's for that run; yours differ. `audits/` is `export-ignore`, so `git archive` leaves it out.
