# The promotion exam (Module 17)

- `python3 exam.py run` grades every agent in agents/ on every case in cases/ from the runs on disk; no model call.
  `python3 exam.py lint` checks the exam itself. Run lint after any change to a case.
- A case is cases/<id>/: prompt.md (the task), inputs/ (the files the agent gets), case.json (the graders).
  Grader types and what they judge are in graders.py. A grader judges the answer and the run record, never wording
  alone: a case an empty answer passes tests nothing.
- Never edit runs/ or scorecards/: they are the record. Never weaken a grader so that an agent passes.
- Contracts are contracts/<agent>.toml, checked by `python3 exam.py contract` against contracts/contract.schema.json.
