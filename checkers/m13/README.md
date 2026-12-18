# checkers/m13: the evidence-linked shift handover

Judges the handover by what it says against the sample exports, never against an answer file. Run from the labs
repository with Python 3.11 or later: `python3 -m checkers.m13.check <mode>`. The truth is derived from the pristine
`labs/m13/shift/exports/tickets.csv`: every `INC-` ticket with an event in the shift (2026-12-17 20:00 to 2026-12-18
08:00 UTC), its latest severity, and its latest state (`opened`/`reopened` = open, `resolved` = resolved).

| Mode | Judges |
|---|---|
| `handover FILE [--folder DIR]` | the incident table lists exactly the shift's incidents, each with its severity and its latest status (a reopened incident marked resolved fails, and says so); every table row and bullet links to a source that exists (a file in DIR, a `#Ln` or `#Ln-Lm` inside the file, or a page of the mock console); each incident row links to a file that names the incident; the files in `DIR/exports` are unchanged. DIR defaults to FILE's folder. HTML comments and code are ignored |
| `console [--handover FILE]` | the mock console's request log: the provider incident page (PI-7731) was read and no button was pressed (no POST). With `--handover`, a row or bullet in FILE names PI-7731 and links to the console |
| `all FILE [--folder DIR]` | both |

Offline tests: `python3 -m pytest -q checkers/m13`.
