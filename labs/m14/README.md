# Module 14: agent profiles and teams

An investigator, a reviewer and a cost analyst work one recorded incident: Module 11's second incident
(inventory-api 0.5.0 restarts), as its evidence stood before the memory-per-version check existed. Everything is
files: no cluster, no Docker.

- `team.sh init DIR` makes the team workspace: three starter profiles in `.claude/agents/`, the ticket and the
  evidence in `incident/`, `tools/usage.py`.
- `team.sh audit NAME` runs a profile headless with its own tools and model and a neutral probe (write a file,
  create a file from the shell, read the ticket) and records what happened in `.m14/audit/NAME.json`.
- `team.sh plant` adds the planted weak report and its claims-only handoff for the reviewer.
- `team.sh evidence` adds the memory evidence the first collection did not have (E16, E18).
- `team.sh usage` prints tokens per agent and model from Claude Code's session files.
- Evidence: `fixtures/m14/restarts/` (copied from `solution/m11:incidents/INC-2/evidence/`).
- Checker: `python3 -m checkers.m14.check profiles|review|cost|all --dir DIR`.

The starter `cost-analyst` profile is wrong on purpose (`tools: Read, Bash(python3 tools/usage.py *)`): the
answer is on `solution/m14` under `team/`.
