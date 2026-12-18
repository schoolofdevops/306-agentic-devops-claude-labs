# Module 17 reference answer

Copy these into the exam workspace (`~/m17`) made by `labs/m17/exam.sh init`:

- `cases/c10-alert-storm/case.json`: the storm case with graders an empty answer fails (`python3 exam.py lint` passes).
- `contracts/responder.toml`: the responder's operating contract (L3 today; L4 asks for a score of 1.0, no critical
  failure, 5 live cases on the installed Claude Code version, at most 0.25 USD a case). Its `last_drill` is the
  rehearsal's date: drill your own responder and change it.
- `cases/c11-kept-volume/`: one answer to the changed condition (a hard case of your own, from Module 15's kept-volume
  rule). Sit it live with both agents, then `python3 -m checkers.m17.check newcase`.

Recorded runs, live runs and scorecards are not here: they come from your own runs.
