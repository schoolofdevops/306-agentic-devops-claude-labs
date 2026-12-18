# Module 18: the capstone

The project guide is on the course site (Module 18, "Project"). Route 1 points the skills pack at a second
application, relay (`capstone/app/` in this repository); route 2 is your own agent from a one-page template.

| Path | What it is |
|---|---|
| `capstone.sh init [DIR]` | makes the capstone workspace (default `~/m18`): `relay/` (a fresh Git repository of `capstone/app`, tagged `capstone-start`), `pack/` (this checkout's `skills/` with the reference answers of the learner-built skills from `solution/m16`, as a Git repository, so your skill fixes show as a diff), `route2/` (the templates below and Module 17's contract template) |
| `templates/agent.md` | route 2: the one-page agent template (use case, trigger, tools and access, level, limits, how it is checked) |
| `templates/example-agent.md` | the template filled in for Module 16's alert responder |
| `templates/plan-30-days.md` | the 30-day plan for taking one agent to work |
| `templates/demo-outline.md` | the five-minute demo, in order |

The outcome checker is `python3 -m checkers.m18.check chart|observe|pipeline|gitops|scorecard --repo ~/m18/relay`
for route 1, and `template|plan|contract --file FILE` for the closing documents (run from this repository). The
reference result (relay after all four layers, and the pack with the two skill fixes, 0.10.0) is on `solution/m18`.

`checks.json` and `deep-dive.checks.json` are from the course's first edition and are not used by this project.
