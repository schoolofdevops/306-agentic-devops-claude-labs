# Module 17: the promotion exam and the operating contract

The project guide is on the course site (Module 17, "Project"). Everything here is files and `claude -p`; no cluster.
The optional drill reuses Module 16's responder (`labs/m16/platform.sh init`, its virtual environment).

| Path | What it is |
|---|---|
| `exam.sh init [DIR]` | makes the exam workspace (default `~/m17`) from `workspace/` and `fixtures/m17/` |
| `workspace/exam.py` | the exam: `run` (grade every agent on every case from the runs on disk; `--live` runs agents for real first, each with `--max-budget-usd`, plus a session cap), `lint`, `promote`, `contract`, `card`, `drill` |
| `workspace/graders.py` | the graders: they judge the answer and the run record (tool calls, changed files), never with a model |
| `workspace/contract.py`, `workspace/contracts/` | the operating contract: `contract.schema.json`, `TEMPLATE.toml`, the investigator's contract |
| `workspace/cases/` | ten cases, each from a module's outcome check or a recorded failure (M2, M11, M12, M14, M15, M16): `case.json` (graders), `prompt.md`, `inputs/` |
| `workspace/agents/` | Module 14's investigator and Module 16's responder as profiles (prompt, tools, model) |
| `workspace/telemetry/` | Module 2's Prometheus and Grafana with an `agent` label and the dashboard `northstar-agents` |
| `tests/` | offline tests for the runner, graders and contract (`python3 -m pytest -q labs/m17/tests`) |

`fixtures/m17/`: `agents/quick-closer.md` (the planted bad agent), `recorded/` (the rehearsal's live runs of all
three agents, sanitized: answer, tool calls with paths relative to the case, cost, model, Claude Code version),
`drills/investigator.json` (the runner's kill switch stopping a real run), `c10-graders-by-agents.json` (what the
responder and quick-closer wrote when asked to write the graders of the case they would sit).

The outcome checker is `python3 -m checkers.m17.check exam|bad|lint|live|contract|drill|all --dir ~/m17`.
`checks.json` and `deep-dive.checks.json` are from the course's first edition and are not used by this project.
