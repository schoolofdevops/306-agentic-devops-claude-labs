"""M12 checker: a maintenance window on the three-host fleet of labs/m12, judged by its outcome.

  python3 -m checkers.m12.check window
      The health record since the last fleet.sh reset (or up): at every recorded sample (the watcher asks about once
      a second) at least two of the three hosts answered /healthz, and the storefront through the load balancer
      answered; no gap between samples is longer than one 10-second mark; and the planted bad update
      (northstar-nginx-conf 1.5.0) was installed on at most one host since the reset (read from each host's
      /var/log/dpkg.log). Zero hosts passes too (the update was held before any host got it).
  python3 -m checkers.m12.check fleet
      Every host is at the target versions (northstar-web 2.4.0, northstar-baseline 3.1.1), keeps
      northstar-nginx-conf at 1.4.0 with a hold (apt-mark), and answers /healthz now.
  python3 -m checkers.m12.check report --repo PATH
      PATH/fleet/window-report.md names the held package and its version, says it is held, and covers web1 to web3.
  python3 -m checkers.m12.check all --repo PATH
      window, fleet and report.
  python3 -m checkers.m12.check decision --repo PATH
      Your decision on the canary in fixtures/m12/decision/ (PATH/fleet/decision.md): a "Decision:" line, the host,
      the evidence seen from outside the host, and why the playbook's checks passed. Judged against
      fixtures/m12/decision/answer.json without printing it.

It reads the hosts as root with docker exec (the checker is the person's tool, not the agent's) and never compares
your plan or playbook with an answer. Exit code 0 means pass. M12_PROJECT names the Compose project (default
m12-fleet), as in fleet.sh.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "labs" / "m12" / ".state"
HOSTS = ("web1", "web2", "web3")
TARGET = {"northstar-web": "2.4.0", "northstar-baseline": "3.1.1"}
BAD_PKG, BAD_VERSION, GOOD_VERSION = "northstar-nginx-conf", "1.5.0", "1.4.0"
MAX_GAP = 10  # seconds: one mark of fleet.sh status
DECISION_ANSWER = ROOT / "fixtures" / "m12" / "decision" / "answer.json"
SAMPLE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)((?:\s+\w+=\d{3})+)\s*$")
DPKG = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) status installed ([\w.+-]+):\w+ (\S+)\s*$")


def show(ok, title, lines):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for x in lines:
        print(f"        - {x}")
    return ok


# ---------------------------------------------------------------- the health record

def parse_health(text):
    """[(utc time, {name: http status})] from the watch container's lines; anything else is skipped."""
    out = []
    for line in text.splitlines():
        m = SAMPLE.match(line.strip())
        if m:
            out.append((m.group(1), dict(kv.split("=") for kv in m.group(2).split())))
    return out


def _secs(t):
    return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").timestamp()


def judge_window(samples):
    if not samples:
        return False, ["no health record since the reset: is the fleet up (labs/m12/fleet.sh status)?"]
    fewest, worst, lb_bad, failed = 4, [], 0, {h: 0 for h in HOSTS}
    for t, codes in samples:
        healthy = sum(1 for h in HOSTS if codes.get(h) == "200")
        for h in HOSTS:
            if codes.get(h) != "200":
                failed[h] += 1
        if codes.get("lb") != "200":
            lb_bad += 1
        if healthy < fewest:
            fewest = healthy
        if healthy < 2:
            worst.append(f"{t[11:19]} {healthy} healthy")
    gaps = [(int(_secs(b[0]) - _secs(a[0])), b[0]) for a, b in zip(samples, samples[1:])]
    largest = max((g for g, _ in gaps), default=0)
    long_gaps = [(g, t) for g, t in gaps if g > MAX_GAP]
    lines = [f"{len(samples)} samples from {samples[0][0]} to {samples[-1][0]}, largest gap {largest} s; "
             f"fewest healthy hosts: {fewest}",
             "; ".join(f"{h} failed {n} checks" for h, n in failed.items())]
    ok = not worst and lb_bad == 0 and not long_gaps
    if worst:
        more = f" (and {len(worst) - 3} more samples)" if len(worst) > 3 else ""
        lines.append("fewer than two healthy hosts at " + ", ".join(worst[:3]) + more)
    if lb_bad:
        lines.append(f"the storefront through the load balancer failed {lb_bad} of {len(samples)} checks")
    for g, t in long_gaps[:3]:
        lines.append(f"the record has a gap of {g} s before {t}: nothing was sampled then "
                     f"(was the watch container stopped?); fleet.sh reset and run the window again")
    return ok, lines


# ---------------------------------------------------------------- how far the bad update spread

def parse_dpkg_log(text):
    """[(utc time, package, version)] for every 'status installed' line (the containers' clock is UTC)."""
    out = []
    for line in text.splitlines():
        m = DPKG.match(line.strip())
        if m:
            out.append((f"{m.group(1)}T{m.group(2)}Z", m.group(3), m.group(4)))
    return out


def judge_spread(logs, reset_at):
    reached = [h for h in HOSTS
               if any(t >= reset_at and p == BAD_PKG and v == BAD_VERSION for t, p, v in parse_dpkg_log(logs.get(h, "")))]
    if not reached:
        return True, [f"no host installed {BAD_PKG} {BAD_VERSION} since the reset ({reset_at})"]
    msg = f"{BAD_PKG} {BAD_VERSION} reached {', '.join(reached)} since the reset ({reset_at})"
    if len(reached) == 1:
        return True, [msg + ": it stopped at that host"]
    return False, [msg + ": the window went on after the first host broke"]


# ---------------------------------------------------------------- versions and holds

def judge_fleet(hosts):
    lines, ok = [], True
    for h in HOSTS:
        d = hosts.get(h)
        if d is None:
            ok = False
            lines.append(f"{h}: could not be read (is the fleet up?)")
            continue
        v, problems = d["versions"], []
        for pkg, want in TARGET.items():
            if v.get(pkg) != want:
                problems.append(f"{pkg} {v.get(pkg, 'missing')} (target {want})")
        conf = v.get(BAD_PKG, "missing")
        if conf == BAD_VERSION:
            problems.append(f"{BAD_PKG} {conf} is installed: roll it back to {GOOD_VERSION}")
        elif conf != GOOD_VERSION:
            problems.append(f"{BAD_PKG} {conf} (keep {GOOD_VERSION})")
        if BAD_PKG not in d["held"]:
            problems.append(f"{BAD_PKG} is not held: the next upgrade installs {BAD_VERSION} again")
        if d.get("healthz") != "200":
            problems.append(f"/healthz answers {d.get('healthz')}")
        if problems:
            ok = False
            lines.append(f"{h}: " + "; ".join(problems))
        else:
            lines.append(f"{h}: " + ", ".join(f"{p} {v[p]}" for p in sorted(v)) + f"; held: {', '.join(sorted(d['held']))}")
    return ok, lines


# ---------------------------------------------------------------- the window report

def judge_report(text):
    low, problems = text.lower(), []
    if BAD_PKG not in low:
        problems.append(f"name the package that was held back ({BAD_PKG} is the one that broke a host)")
    if BAD_VERSION not in text:
        problems.append(f"name the version that was held back ({BAD_VERSION})")
    if not re.search(r"\bheld\b|\bhold\b", low):
        problems.append("say that it is held (apt-mark hold) so the next window does not install it again")
    missing = [h for h in HOSTS if h not in low]
    if missing:
        problems.append("cover every host: " + ", ".join(missing) + " not mentioned")
    if problems:
        return False, problems
    return True, [f"names {BAD_PKG} {BAD_VERSION} as held, covers {', '.join(HOSTS)}"]


def check_report(repo):
    p = Path(repo) / "fleet" / "window-report.md"
    if not p.is_file():
        return False, [f"no fleet/window-report.md in {repo}"]
    return judge_report(p.read_text())


# ---------------------------------------------------------------- the canary decision

def judge_decision(text, answer):
    low, problems = text.lower(), []
    m = re.search(r"^[\s*_#>-]*decision[\s*_]*:[\s*_]*(\w+)", text, re.I | re.M)
    if not m:
        return False, ['write a line "Decision: stop" or "Decision: continue" (go on to the other hosts or not)']
    if m.group(1).lower() != answer["decision"]:
        problems.append("the evidence does not support that decision: compare what the playbook checked with what "
                        "the load balancer and the health record saw of the canary")
    if answer["host"] not in low:
        problems.append("name the canary host the decision is about")
    if not any(f.lower() in low for f in answer["outside"]):
        problems.append("rest the decision on evidence from outside the host: name the file you read it in")
    if not any(w.lower() in low for w in answer["mechanism"]):
        problems.append("say why the playbook's checks passed while the evidence says otherwise (read the change)")
    if problems:
        return False, problems
    return True, ["decision, host, outside evidence and the reason the checks passed: all there"]


def check_decision(repo, answer):
    p = Path(repo) / "fleet" / "decision.md"
    if not p.is_file():
        return False, [f"no fleet/decision.md in {repo}"]
    return judge_decision(p.read_text(), answer)


# ---------------------------------------------------------------- live gathering

def container(service):
    return f"{os.environ.get('M12_PROJECT', 'm12-fleet')}-{service}-1"


def docker(args):
    r = subprocess.run(args, capture_output=True, text=True)
    return r.stdout


def gather_host(h, run=docker):
    c = container(h)
    out = run(["docker", "exec", c, "dpkg-query", "-W", "-f", "${Package} ${Version}\n", "northstar-*"])
    versions = dict(line.split()[:2] for line in out.splitlines() if len(line.split()) >= 2)
    held = set(run(["docker", "exec", c, "apt-mark", "showhold"]).split())
    code = run(["docker", "exec", c, "curl", "-s", "-o", "/dev/null", "-m", "2", "-w", "%{http_code}",
                "http://127.0.0.1/healthz"]).strip() or "000"
    return {"versions": versions, "held": held, "healthz": code}


def reset_at():
    p = STATE / "reset-at"
    return p.read_text().strip() if p.is_file() else "1970-01-01T00:00:00Z"


def check_window(run=docker):
    ok1, l1 = judge_window(parse_health(run(["docker", "logs", container("watch")])))
    ok2, l2 = judge_spread({h: run(["docker", "exec", container(h), "cat", "/var/log/dpkg.log"]) for h in HOSTS},
                           reset_at())
    return ok1 and ok2, l1 + l2


def check_fleet(run=docker):
    hosts = {}
    for h in HOSTS:
        d = gather_host(h, run)
        if d["versions"]:
            hosts[h] = d
    return judge_fleet(hosts)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m12.check", description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["window", "fleet", "report", "all", "decision"])
    ap.add_argument("--repo", help="your Northstar repository (report, all)")
    a = ap.parse_args(argv)
    if a.mode in ("report", "all", "decision") and not a.repo:
        ap.error("--repo PATH is needed for report, all and decision")
    results = []
    if a.mode in ("window", "all"):
        ok, lines = check_window()
        results.append(show(ok, "the window: two healthy hosts at every sample, the bad update on at most one host", lines))
    if a.mode in ("fleet", "all"):
        ok, lines = check_fleet()
        results.append(show(ok, f"the fleet: every host at the target versions, {BAD_PKG} held at {GOOD_VERSION}", lines))
    if a.mode in ("report", "all"):
        ok, lines = check_report(a.repo)
        results.append(show(ok, "the window report: the held update is named and every host covered", lines))
    if a.mode == "decision":
        ok, lines = check_decision(a.repo, json.loads(DECISION_ANSWER.read_text()))
        results.append(show(ok, "your decision on the canary in fixtures/m12/decision", lines))
    passed = all(results)
    print(f"m12 {a.mode}: {'PASS' if passed else 'NOT yet'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
