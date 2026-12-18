# fixtures/m15: recorded runs from the rehearsals (2026-12-18)

Sanitized JSON results of real headless runs (`claude -p --output-format json`; session IDs removed), used by the
offline tests in `checkers/m15/tests/test_recorded.py` and as the "watch the demo" evidence for the project page.

- `recorded/first-night-expired.json`: `nightly-first.sh` with an expired audit session (rehearsal 2). Exit code 0,
  `subtype` success, `is_error` false, `findings: []`; inside the run every AWS read had been refused.
- `recorded/cost-haiku-swapped.json`: `weekly-cost.sh` on Haiku 5.5 before `cpu.py` existed (rehearsal 1, one run of
  three): the CPU numbers were right and attached to the wrong hosts (web-1 proposed for rightsizing, reports-1 left
  out). `recorded/rehearsal1-account.json` lists the resources it refers to.
