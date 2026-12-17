# checkers/m9: observability and SLOs

Judges outcomes, never compares files with an answer. Run from the labs repository; the live modes need the stack
from `labs/m9/up.sh` and use the same port variables.

| Mode | Judges |
|---|---|
| `draft --file F --repo R` | Your turn first: one objective per service, each with a user action and a code path that exists, 4xx not counted as failure |
| `slo --repo R` | `observability/slo.toml` is accepted by `burn_rules.py`; every `code_path` exists; an objective per service; `rules/slo.yml` is exactly what the script generates; `docs/slo.md` names every objective |
| `metrics` | both scrape jobs up, each with a request counter labelled by status or code |
| `blip` | 60 s of traffic, every inventory call fails for 10 s, then 100 s more (10 s settle, 90 s watch). No `severity=page, burn=fast` alert in firing state at any rule evaluation from the moment the fault is switched on to the end of the watch, read from Prometheus's stored `ALERTS` series, so a page that fires and resolves between polls still fails it. Refused if Prometheus evaluated the rules fewer than 90% of the times due in that span. Slow-burn pages fail it only when their 30-minute window was at least 90% full before the blip and the objectives counted no errors in it (no earlier fault test inside it); otherwise they are reported with the reason they are not judged. The blip must fail some requests |
| `fire` | 60 s of traffic, 70% of inventory calls fail: a fast-burn page fires within 300 s and reaches Alertmanager; prints the time |
| `all --repo R` | slo, metrics, blip, fire |
| `traffic` | not a check: steady traffic for dashboards |

`blip`, `fire` and `yourcall` refuse to run while Prometheus holds less than 90% of the 5-minute fast-burn window, while
that window still holds errors from an earlier fault test (a blip on top of it pages; a fault pages sooner), or while a
fast-burn page is firing.

In `blip` and `fire`, each objective whose service answered with 5xx must have counted **some** errors (more than 0).
That proves the objective can see failures on its service, not that it counted all of them: background traffic and
`increase()` estimates make an exact per-request match impossible here.

Offline tests: `python -m pytest checkers/m9` (the checker and `skills/observability-setup/scripts/burn_rules.py`).
