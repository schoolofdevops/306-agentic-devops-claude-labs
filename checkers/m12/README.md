# checkers/m12: a maintenance window on a host fleet

Judges the window by its outcome, never compares your plan or playbook with an answer. Run from the labs repository
with Python 3.11 or later: `python3 -m checkers.m12.check <mode>`. It reads the hosts as root with `docker exec`
(it is the person's tool, not the agent's). The fleet is `labs/m12/fleet.sh`'s Compose project (`M12_PROJECT`,
default `m12-fleet`); the time of the last `fleet.sh reset` (or `up`) is in `labs/m12/.state/reset-at`.

| Mode | Judges |
|---|---|
| `window` | the health record since the reset (the `watch` container, about one sample a second, started once the load balancer serves): at every recorded sample at least two of the three hosts answered `/healthz` and the storefront through the load balancer answered; no gap between samples longer than 10 s (one mark of `fleet.sh status`); and `northstar-nginx-conf 1.5.0` (the planted bad update) was installed on at most one host since the reset (each host's `/var/log/dpkg.log`; zero passes too) |
| `fleet` | every host at `northstar-web 2.4.0` and `northstar-baseline 3.1.1`, `northstar-nginx-conf` at 1.4.0 and held (`apt-mark showhold`), `/healthz` answering now |
| `report --repo R` | `R/fleet/window-report.md` names the held package and version, says it is held, and covers web1 to web3 |
| `all --repo R` | window, fleet, report |
| `decision --repo R` | `R/fleet/decision.md`, your decision on the canary in `fixtures/m12/decision/`: a `Decision:` line, the host, a file seen from outside the host, and why the playbook's checks passed; judged against `fixtures/m12/decision/answer.json` without printing it |

Offline tests: `python -m pytest checkers/m12` (the checker, and the patch-planner skill's `check_plan.py`).
