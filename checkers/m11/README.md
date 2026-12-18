# checkers/m11: root cause analysis and troubleshooting

Judges outcomes and evidence, never compares a report's words with an answer. Run from the labs repository with Python
3.11 or later (`tomllib`): `python3 -m checkers.m11.check <mode>`. What was planted in each incident is read from
`labs/m11/.state/` (written by `labs/m11/rca.sh start`), which the investigator's settings deny Claude.

| Mode | Judges |
|---|---|
| `skill [--skills PATH]` | `incident-investigator/queries.toml` parses and has a memory query that keeps versions apart (no aggregation, or `by` with `pod` or `rollouts_pod_template_hash`) |
| `reports --repo R` | `R/incidents/INC-1..3/report.md`: the form (status, at least 3 timeline rows with links, `Change:` and `Confidence:`, a link on every claim, something ruled out, every link resolving to an evidence file); incidents 1 and 2 name the planted merge or commit; incident 2 links memory evidence; incident 3 is inconclusive with `Change: none`; incident 1's "Verify the fix" links evidence collected after the next commit on `gitops/main` |
| `live [--context kind-m11-rca]` | Argo CD `Synced`/`Healthy`, the inventory-api Service exists, no 0.5.0 pod, more than 5 stock reads a second (Prometheus on `PROMETHEUS_PORT`, default 30090) |
| `all --repo R` | skill, reports, live |
| `inc4 --repo R` | `R/incidents/INC-4/verdict.md`, the learner's own verdict on the evidence bundle in `fixtures/m11/inc4/`: a status, `Change:`, links that resolve, and (for this incident) the planted change named with links to the files that show the timing and the mechanism; judged against `fixtures/m11/inc4/answer.json` without printing it |

Offline tests: `python -m pytest checkers/m11` (the checker, its `inc4` mode, and the skill's `collect.py` and
`check_report.py`).

The reports mode checks that a link resolves to a file and, for the verification, the file's collected time; it does not
read whether the file supports the claim. That is the learner's grading.
