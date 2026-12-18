# Module 14 reference answer (review run, 2026-12-18)

- `.claude/agents/`: the three profiles after the audit. The cost analyst has `tools: Read, Glob` (the starter's
  `Bash(python3 tools/usage.py *)` gave it all of Bash) and its prompt names `incident/evidence/index.md`; a person
  runs `tools/usage.py` and saves `incident/usage.txt`.
- `incident/review.md`: the reviewer's verdict on the planted claims (Opus); `incident/reviewer-reads.txt`: what the
  main session told it ("incident/handoff.md") and every file it read (the handoff and evidence, no ticket).
- `incident/cost.md`, `incident/usage.txt`: the review run's estimates by `/cost` (one agent 0.1768 USD, session
  211f7ce9; team through the reviewer 0.71 USD, session 3a38d569; with the cost analyst 0.80 USD). In the first
  rehearsal the cost analyst counted the reads missing at 05:33 to 05:36 (the earlier Service removal) as this
  incident's impact; in the review run it placed them correctly. Its numbers still need checking.
- `incident2/plan.md`: one plan for the second incident that passes `check second` (split by source, a reviewer, a
  claims handoff, a stop condition). Other plans pass too; the reasoning is for a person to review.

Wording differs on every run. The checker judges outcomes: `python3 -m checkers.m14.check all --dir <workspace>` and `check second`.
