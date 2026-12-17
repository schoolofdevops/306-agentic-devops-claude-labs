# checkers/m9: observability and SLOs

Judges outcomes, never compares files with an answer. Run from the labs repository; the live modes need the stack
from `labs/m9/up.sh` and use the same port variables.

| Mode | Judges |
|---|---|
| `draft --file F --repo R` | Your turn first: one objective per service, each with a user action and a code path that exists, 4xx not counted as failure |
| `slo --repo R` | `observability/slo.toml` is accepted by `burn_rules.py`; every `code_path` exists; an objective per service; `rules/slo.yml` is exactly what the script generates; `docs/slo.md` names every objective |
| `metrics` | both scrape jobs up, each with a request counter labelled by status or code |
| `blip` | 60 s of traffic, every inventory call fails for 10 s: no `severity=page, burn=fast` alert in the next 90 s, and the blip did fail some requests |
| `fire` | 60 s of traffic, 70% of inventory calls fail: a fast-burn page fires within 300 s and reaches Alertmanager; prints the time |
| `all --repo R` | slo, metrics, blip, fire |
| `traffic` | not a check: steady traffic for dashboards |

Offline tests: `python -m pytest checkers/m9` (the checker and `skills/observability-setup/scripts/burn_rules.py`).
