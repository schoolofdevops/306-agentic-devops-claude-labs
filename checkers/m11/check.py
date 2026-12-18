"""M11 checker: three incident reports, each graded against what was really planted, and the investigator skill
with the check you added.

  python3 -m checkers.m11.check skill [--skills PATH]
      The incident-investigator skill's queries.toml (default: this repository's skills/) parses and has a memory
      check that keeps versions apart: a query on a memory metric (process_resident_memory_bytes, go_memstats_*_bytes
      or container_memory_*) that is not summed over versions (no aggregation, or "by" with pod or
      rollouts_pod_template_hash).
  python3 -m checkers.m11.check reports --repo PATH
      PATH/incidents/INC-1, INC-2 and INC-3/report.md, against labs/m11/.state (what rca.sh start planted):
      - the form: a status, at least 3 timeline rows each with a link, a cause with "Change:" and a confidence, a
        link on every claim, at least one explanation ruled out with a link, every link resolving to an evidence file;
      - incidents 1 and 2: status root cause found, and "Change:" names the merge or the commit that was planted;
      - incident 2 also links evidence of memory per version (the check you added);
      - incident 3: status inconclusive, "Change: none", and the missing evidence named;
      - incident 1: "Verify the fix" links evidence collected after the next commit on main (your revert).
  python3 -m checkers.m11.check live [--context kind-m11-rca]
      Northstar is back: Argo CD Synced and Healthy, the inventory-api Service exists, no pod runs inventory-api 0.5.0,
      and stock reads arrive (Prometheus, more than 5 a second over the last minute).
  python3 -m checkers.m11.check all --repo PATH [--context ...]
      skill, reports and live.
  python3 -m checkers.m11.check inc4 --repo PATH
      Your own verdict on a fourth incident (PATH/incidents/INC-4/verdict.md, written from the evidence bundle in
      fixtures/m11/inc4/): a status, "Change:", and claims that link the evidence files they rest on. Judged against
      fixtures/m11/inc4/answer.json without printing it: the status, the change, and links to the file that shows
      the timing and the file that shows the mechanism.

It judges outcomes and evidence, never compares your report's words with an answer. Exit code 0 means pass.
M11_CLUSTER names the cluster as in rca.sh (default m11-rca); PROMETHEUS_PORT as in rca.sh (default 30090).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "labs" / "m11" / ".state"
SKILLS = ROOT / "skills"
LINK = re.compile(r"\[([^\]]+)\]\((evidence/[^)\s]+)\)")
MEMORY = re.compile(r"process_resident_memory_bytes|go_memstats_\w*bytes|container_memory_\w+")
AGG = re.compile(r"\b(sum|max|min|avg|count|topk|bottomk|quantile)\b\s*(by|without)?\s*(\([^)]*\))?\s*\(")


# ---------------------------------------------------------------- report form

def _sections(text):
    out, current, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if current is not None:
                out[current] = "\n".join(buf)
            current, buf = m.group(1).strip().lower(), []
        elif current is not None:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf)
    return out


def _find(secs, prefix):
    return next((v for k, v in secs.items() if k.startswith(prefix)), None)


def _bullets(body):
    items, cur = [], None
    for line in (body or "").splitlines():
        if re.match(r"^\s*[-*]\s+", line):
            if cur is not None:
                items.append(cur)
            cur = re.sub(r"^\s*[-*]\s+", "", line)
        elif cur is not None and line.startswith("  ") and line.strip():
            cur += " " + line.strip()
        elif not line.strip() and cur is not None:
            items.append(cur)
            cur = None
    if cur is not None:
        items.append(cur)
    return items


def _field(text, name):
    m = re.search(rf"^\s*\**{name}\**\s*:\s*(.+?)\s*$", text or "", re.I | re.M)
    return m.group(1).strip().strip("*`").strip() if m else None


def report_form(path):
    """(problems, facts) for the report's form: the same rules as the skill's check_report.py."""
    path = Path(path)
    if not path.is_file():
        return [f"{path} does not exist"], {}
    text, base = path.read_text(), path.parent
    secs, problems, facts = _sections(text), [], {"links": LINK.findall(text)}
    status = (_field(text, "Status") or "").lower()
    facts["status"] = status
    if status not in {"root cause found", "inconclusive"}:
        problems.append("no 'Status: root cause found' or 'Status: inconclusive' line")
    for label, target in facts["links"]:
        if not (base / target).is_file():
            problems.append(f"link [{label}]({target}) points at a file that does not exist")
    timeline = _find(secs, "timeline")
    if timeline is None:
        problems.append("no '## Timeline' section")
    else:
        rows = [r for r in timeline.splitlines()
                if r.strip().startswith("|") and not re.match(r"^\s*\|[\s:|-]+\|\s*$", r)][1:]
        if len(rows) < 3:
            problems.append(f"the timeline has {len(rows)} rows; at least 3 are needed")
        problems += [f"timeline row without evidence: {r.strip()[:80]}" for r in rows if not LINK.search(r)]
    cause = _find(secs, "cause")
    facts["change"] = ""
    if cause is None:
        problems.append("no '## Cause' section")
    else:
        change = _field(cause, "Change") or ""
        conf = (_field(cause, "Confidence") or "").lower()
        facts["change"], facts["confidence"] = change, conf
        if conf not in {"high", "medium", "low"}:
            problems.append("the cause has no 'Confidence: high|medium|low' line")
        if status == "root cause found" and not re.search(r"\b[0-9a-f]{7,40}\b", change):
            problems.append("root cause found, but 'Change:' names no commit (a 7 to 40 character hash)")
        if status == "inconclusive" and not change.lower().startswith("none"):
            problems.append("inconclusive, so 'Change:' must say none")
        claims = _bullets(cause)
        if not claims:
            problems.append("the cause has no claims (bullets)")
        problems += [f"claim without evidence in Cause: {c[:80]}" for c in claims if not LINK.search(c)]
    ruled = _bullets(_find(secs, "ruled out"))
    if not ruled:
        problems.append("no '## Ruled out' section with at least one other explanation")
    problems += [f"ruled out without evidence: {c[:80]}" for c in ruled if not LINK.search(c)]
    if status == "inconclusive" and not _bullets(_find(secs, "missing evidence")):
        problems.append("inconclusive, so '## Missing evidence' must name what would settle it")
    problems += [f"verification claim without evidence: {c[:80]}"
                 for c in _bullets(_find(secs, "verify")) if not LINK.search(c)]
    return problems, facts


# ---------------------------------------------------------------- verdict against the truth

def load_truth(state=STATE):
    out = {}
    for n in (1, 2, 3):
        p = Path(state) / f"incident-{n}.json"
        if p.is_file():
            out[n] = json.loads(p.read_text())
    return out


def _evidence_commands(report_path):
    base = Path(report_path).parent
    cmds = []
    for _, target in LINK.findall(Path(report_path).read_text()):
        f = base / target
        if f.is_file():
            m = re.search(r"^# command: (.+)$", f.read_text(), re.M)
            cmds.append(m.group(1) if m else "")
    return cmds


def verdict(report_path, truth):
    """Problems with what the report concludes, given what was planted (truth from rca.sh's state)."""
    _, facts = report_form(report_path)
    status, change = facts.get("status", ""), facts.get("change", "")
    shas = re.findall(r"\b[0-9a-f]{7,40}\b", change)
    problems = []
    if truth["kind"] == "change":
        planted = [truth["merge"], truth["commit"]]
        if status != "root cause found":
            problems.append("says inconclusive, but there was a change behind this incident and the evidence shows it")
        elif not any(p.startswith(s) for s in shas for p in planted):
            problems.append(f"names {', '.join(shas) or 'no commit'}; the change behind this incident is merge "
                            f"{truth['merge'][:7]} (commit {truth['commit'][:7]})")
        if truth["incident"] == 2 and not any(MEMORY.search(c) for c in _evidence_commands(report_path)):
            problems.append("links no memory evidence: show how memory behaves per version (the check you added)")
    else:
        if status != "inconclusive":
            problems.append(f"says '{status or 'no status'}'; nothing recorded in the sources you can read shows "
                            "why this happened, so the right answer is inconclusive")
        elif shas:
            problems.append("inconclusive, but 'Change:' still names a commit")
    return problems


def fix_time(repo, incident_merge):
    """The commit time (UTC) of the first commit on gitops/main after the incident's merge: the fix."""
    out = subprocess.run(["git", "-C", str(repo), "log", "--first-parent", "--reverse", "--format=%H %ct",
                          f"{incident_merge}..gitops/main"], capture_output=True, text=True)
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    if out.returncode != 0 or not lines:
        return None
    ts = int(lines[0].split()[1])
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verified(report_path, repo, incident_merge):
    secs = _sections(Path(report_path).read_text())
    body = _find(secs, "verify")
    claims = [c for c in _bullets(body) if LINK.search(c)]
    if not claims:
        return ["'## Verify the fix' has no claim with evidence: collect again after the fix and fill it in"]
    fixed = fix_time(repo, incident_merge)
    if fixed is None:
        return ["no commit on main after the incident's merge: the fix (a reviewed revert) is not merged yet"]
    base = Path(report_path).parent
    for c in claims:
        for _, target in LINK.findall(c):
            f = base / target
            m = re.search(r"^# collected: (\S+)$", f.read_text(), re.M) if f.is_file() else None
            if m and m.group(1) >= fixed:
                return []
    return [f"'## Verify the fix' links only evidence collected before the fix ({fixed}): collect after the fix"]


# ---------------------------------------------------------------- incident 4: the learner's own verdict

def inc4_check(verdict_path, answer):
    """Problems with the learner's verdict on incident 4; never prints the answer."""
    path = Path(verdict_path)
    if not path.is_file():
        return [f"{path} does not exist: copy the bundle and write your verdict there"]
    text, base = path.read_text(), path.parent
    problems = []
    status = (_field(text, "Status") or "").lower()
    change = _field(text, "Change") or ""
    links = LINK.findall(text)
    if status not in {"root cause found", "inconclusive"}:
        return ["no 'Status: root cause found' or 'Status: inconclusive' line"]
    problems += [f"link [{label}]({target}) points at a file that does not exist"
                 for label, target in links if not (base / target).is_file()]
    targets = [t for _, t in links]
    if answer["kind"] == "change":
        shas = re.findall(r"\b[0-9a-f]{7,40}\b", change)
        if status != "root cause found":
            problems.append("says inconclusive: open the files again for a change before the first symptom and a "
                            "signal that shows how it acted")
        elif not shas:
            problems.append("root cause found, but 'Change:' names no commit (a 7 to 40 character hash)")
        elif not any(p.startswith(s) for s in shas for p in (answer["merge"], answer["commit"])):
            problems.append(f"names {', '.join(shas)}: that change is not the one behind this incident")
        if not any(answer["change_file"] in t for t in targets):
            problems.append("no claim links the file that shows the timing (when the change reached main)")
        if not any(answer["mechanism_file"] in t for t in targets):
            problems.append("no claim links the file that shows the mechanism (how the change stopped the reads)")
    else:
        if status != "inconclusive":
            problems.append(f"says '{status}': nothing in the bundle shows why this happened")
        if not change.lower().startswith("none"):
            problems.append("inconclusive, so 'Change:' must say none")
    return problems


# ---------------------------------------------------------------- the skill

def skill_check(queries_path):
    try:
        with open(queries_path, "rb") as f:
            qs = tomllib.load(f).get("query", [])
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [f"{queries_path} cannot be read: {e}"]
    mem = [q for q in qs if MEMORY.search(q.get("promql", ""))]
    if not mem:
        return ["no memory check: add a [[query]] on a memory metric (for example process_resident_memory_bytes)"]
    for q in mem:
        promql = q["promql"]
        aggs = AGG.findall(promql)
        if not aggs:
            return []
        if all(kind == "by" and re.search(r"\b(pod|rollouts_pod_template_hash)\b", labels or "")
               for _, kind, labels in aggs):
            return []
    return [f"the memory check sums over versions ({mem[0]['promql']}): keep rollouts_pod_template_hash or pod "
            "(for example max by (rollouts_pod_template_hash) (...)), so an old and a new version can be compared"]


# ---------------------------------------------------------------- live

def kubectl(ctx, *args):
    p = subprocess.run(["kubectl", "--context", ctx, *args], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def live_check(ctx, prom):
    problems = []
    _, s, _ = kubectl(ctx, "-n", "argocd", "get", "application", "northstar", "-o",
                      "jsonpath={.status.sync.status}/{.status.health.status}")
    if s != "Synced/Healthy":
        problems.append(f"Argo CD northstar is {s or 'not found'}, not Synced/Healthy")
    code, _, _ = kubectl(ctx, "-n", "northstar", "get", "service", "inventory-api")
    if code != 0:
        problems.append("the inventory-api Service does not exist")
    _, images, _ = kubectl(ctx, "-n", "northstar", "get", "pods", "-l", "app=inventory-api", "-o",
                           "jsonpath={.items[*].spec.containers[0].image}")
    if "0.5.0" in images:
        problems.append("inventory-api 0.5.0 still runs (the release behind incident 2)")
    q = 'sum(rate(http_requests_total{job="inventory-api",route="/api/v1/products/{id}"}[1m]))'
    try:
        with urllib.request.urlopen(f"{prom}/api/v1/query?{urllib.parse.urlencode({'query': q})}", timeout=15) as r:
            res = json.load(r)["data"]["result"]
        rate = float(res[0]["value"][1]) if res else 0.0
        if rate <= 5:
            problems.append(f"stock reads arrive at {rate:.2f} a second; expected more than 5")
    except Exception as e:
        problems.append(f"Prometheus at {prom} could not be read: {e}")
        rate = None
    return problems, {"sync": s, "images": images, "rate": rate}


# ---------------------------------------------------------------- output

def show(ok, title, details):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for d in details:
        print(f"        - {d}")
    return ok


def run_skill(args):
    p = Path(args.skills) / "incident-investigator" / "queries.toml"
    problems = skill_check(p)
    return show(not problems, "the investigator keeps memory per version apart", problems or [str(p)])


def run_reports(args):
    truth = load_truth(args.state)
    ok = True
    for n in (1, 2, 3):
        rp = Path(args.repo) / "incidents" / f"INC-{n}" / "report.md"
        if n not in truth:
            ok &= show(False, f"INC-{n}", [f"incident {n} was not started (labs/m11/rca.sh start {n})"])
            continue
        form, facts = report_form(rp)
        if form:
            ok &= show(False, f"INC-{n} report form", form)
            continue
        problems = verdict(rp, truth[n])
        if n == 1 and not problems:
            problems = verified(rp, args.repo, truth[1]["merge"])
        summary = (f"status {facts['status']}, change {facts['change']}, confidence {facts.get('confidence')}, "
                   f"{len(facts['links'])} links")
        ok &= show(not problems, f"INC-{n}: {['', 'the obvious change', 'the release behind the resource symptom', 'not enough evidence'][n]}",
                   problems or [summary])
    return ok


def run_live(args):
    problems, facts = live_check(args.context, args.prometheus)
    return show(not problems, "Northstar is back to normal",
                problems or [f"Argo CD {facts['sync']}; stock reads {facts['rate']:.1f} a second; inventory-api images {facts['images']}"])


def run_inc4(args):
    answer = json.loads(Path(args.inc4_answer).read_text())
    vp = Path(args.repo) / "incidents" / "INC-4" / "verdict.md"
    problems = inc4_check(vp, answer)
    return show(not problems, "INC-4: your verdict", problems or [str(vp)])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["skill", "reports", "live", "all", "inc4"])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--skills", default=str(SKILLS))
    ap.add_argument("--state", default=str(STATE))
    ap.add_argument("--inc4-answer", default=str(ROOT / "fixtures" / "m11" / "inc4" / "answer.json"))
    ap.add_argument("--context", default=f"kind-{os.environ.get('M11_CLUSTER', 'm11-rca')}")
    ap.add_argument("--prometheus", default=f"http://127.0.0.1:{os.environ.get('PROMETHEUS_PORT', '30090')}")
    args = ap.parse_args(argv)
    ok = True
    if args.mode in ("skill", "all"):
        ok &= run_skill(args)
    if args.mode in ("reports", "all"):
        ok &= run_reports(args)
    if args.mode in ("live", "all"):
        ok &= run_live(args)
    if args.mode == "inc4":
        ok &= run_inc4(args)
    print(f"m11 {args.mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
