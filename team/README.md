# Module 14 reference answer (rehearsal, 2026-12-18)

- `.claude/agents/`: the three profiles after the audit. The cost analyst has `tools: Read, Glob` (the starter's
  `Bash(python3 tools/usage.py *)` gave it all of Bash) and its prompt names `incident/evidence/index.md`; a person
  runs `tools/usage.py` and saves `incident/usage.txt`.
- `incident/review.md`: the reviewer's verdict on the planted claims (Opus, given `incident/handoff.md` only).
- `incident/cost.md`, `incident/usage.txt`: the bill of the rehearsal (one agent 0.1847 USD, team 0.72 USD by
  `/cost`). The cost analyst's customer-impact line counts the reads missing at 05:33 to 05:36, which belong to the
  earlier Service removal (INC-1), not to this incident: its numbers need checking too.

Wording differs on every run. The checker judges outcomes: `python3 -m checkers.m14.check all --dir <workspace>`.
