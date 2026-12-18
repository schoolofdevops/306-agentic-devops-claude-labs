#!/usr/bin/env python3
"""night.py - what the wrapper does after Claude's run: decide if the night worked, file issues, write the report.

The run's exit code is not trusted: a headless run that could read nothing still ends with exit code 0. This script
reads the run's JSON result and decides.

  python3 tools/night.py security RESULT.json LABEL   heartbeat + issue store (issues/SEC-xxxxxxxx.md)
  python3 tools/night.py cost RESULT.json LABEL       heartbeat + reports/savings-LABEL.md
  python3 tools/night.py health RESULT.json LABEL     heartbeat + reports/morning-LABEL.md
  python3 tools/night.py fail KIND LABEL REASON       a failed night with no run (the preflight failed)
  python3 tools/night.py file RESULT.json LABEL       file the findings only, no checks (the first wrapper)
  python3 tools/night.py list                         the issue store

Every mode except list and file appends one line to runs/heartbeat.log and prints it. Exit code 0 means OK, 1 FAILED.
A finding's identity is its check, resource and port, never its wording: the same problem files one issue, however
the run describes it on a given night.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

SECURITY_CHECKS = ("open_ingress", "public_bucket", "unused_key", "drift")
COST_CHECKS = ("idle_volume", "idle_address", "oversized", "missing_tags")
TOTAL = re.compile(r"Total saving:\s*([0-9]+\.[0-9]{2})\s*USD")


def port_of(f: dict):
    """Only an open security group rule has a port in its identity; for the other checks the model may add one."""
    return f.get("port") if f.get("check") == "open_ingress" else None


def issue_id(f: dict) -> str:
    port = "" if port_of(f) is None else str(port_of(f))
    key = f"{f.get('check')}|{f.get('resource_id')}|{port}"
    return "SEC-" + hashlib.sha1(key.encode()).hexdigest()[:8]


def front(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line) if m else {}


def write_issue(path: Path, meta: dict, f: dict):
    head = "\n".join(f"{k}: {v}" for k, v in meta.items())
    body = (f"---\n{head}\n---\n# {f.get('title', '').strip()}\n\n## Evidence\n\n```text\n{f.get('evidence', '').strip()}\n```\n\n"
            f"## Proposed fix\n\n{f.get('proposed_fix', '').strip()}\n")
    path.write_text(body)


def file_findings(ws: Path, findings: list, label: str):
    store = ws / "issues"
    store.mkdir(exist_ok=True)
    new = 0
    for f in findings:
        iid = issue_id(f)
        p = store / f"{iid}.md"
        if p.exists():
            meta = front(p.read_text())
            meta["last_seen"] = label
            meta["nights_seen"] = str(int(meta.get("nights_seen", "1")) + 1)
            text = p.read_text()
            p.write_text(re.sub(r"---\n.*?\n---\n", "---\n" + "\n".join(f"{k}: {v}" for k, v in meta.items()) + "\n---\n",
                                text, count=1, flags=re.S))
        else:
            new += 1
            meta = {"id": iid, "check": f.get("check"), "resource": f.get("resource_id"),
                    "port": "" if port_of(f) is None else port_of(f), "severity": f.get("severity"),
                    "status": "open", "first_seen": label, "last_seen": label, "nights_seen": "1"}
            write_issue(p, meta, f)
    open_count = sum(1 for p in store.glob("SEC-*.md") if front(p.read_text()).get("status") == "open")
    return new, open_count


def beat(ws: Path, line: str, ok: bool) -> int:
    runs = ws / "runs"
    runs.mkdir(exist_ok=True)
    with open(runs / "heartbeat.log", "a") as fh:
        fh.write(line + "\n")
    print(line)
    return 0 if ok else 1


def tail(r: dict) -> str:
    cost = float(r.get("total_cost_usd") or 0)
    return f"cost={cost:.4f}USD denied={len(r.get('permission_denials') or [])}"


def problems_with(r: dict, names) -> list:
    if r.get("is_error"):
        return [f"the run ended with an error ({r.get('subtype')}): {str(r.get('result'))[:120]}"]
    so = r.get("structured_output")
    if not isinstance(so, dict):
        return [f"no structured output ({r.get('subtype')})"]
    checks = {c.get("name"): c for c in so.get("checks") or []}
    out = []
    for n in names:
        c = checks.get(n)
        if c is None:
            out.append(f"{n} not reported")
        elif c.get("error"):
            out.append(f"{n}: {str(c['error'])[:100]}")
        elif not c.get("resources_read"):
            out.append(f"{n} read 0 resources")
    return out


def failed(ws, label, kind, problems, r):
    return beat(ws, f'{label} {kind} FAILED reason="{"; ".join(problems)}" {tail(r)}', False)


def security(ws: Path, r: dict, label: str) -> int:
    probs = problems_with(r, SECURITY_CHECKS)
    if probs:
        return failed(ws, label, "security", probs, r)
    so = r["structured_output"]
    findings = so.get("findings") or []
    new, open_count = file_findings(ws, findings, label)
    read = sum(int(c.get("resources_read") or 0) for c in so["checks"])
    return beat(ws, f"{label} security OK checks=4/4 read={read} findings={len(findings)} new={new} open={open_count} "
                    f"{tail(r)}", True)


def cost(ws: Path, r: dict, label: str) -> int:
    probs = problems_with(r, COST_CHECKS)
    if probs:
        return failed(ws, label, "cost", probs, r)
    so = r["structured_output"]
    m = TOTAL.search(so.get("savings_table") or "")
    stated = re.search(r"[0-9]+\.[0-9]{2}", str(so.get("total_monthly_usd")))
    if not m or not stated or m.group(1) != stated.group(0):
        return failed(ws, label, "cost", [f"the total {so.get('total_monthly_usd')} does not match the script's table "
                                          f"({m.group(1) if m else 'no total line'})"], r)
    rep = ws / "reports"
    rep.mkdir(exist_ok=True)
    lines = [f"# Savings proposal, {label}", "", so.get("summary", "").strip(), "", "## Findings", ""]
    for f in so.get("findings") or []:
        lines += [f"### {f.get('category')}: {f.get('resource_id')} ({f.get('name') or 'no name'})", "",
                  f"- Seen: {f.get('detail')}", f"- Proposed: {f.get('recommendation')}", f"- Risk: {f.get('risk')}", ""]
    lines += ["## The arithmetic (from savings.py)", "", so["savings_table"].strip(), ""]
    (rep / f"savings-{label}.md").write_text("\n".join(lines))
    return beat(ws, f"{label} cost OK checks=4/4 findings={len(so.get('findings') or [])} saving={m.group(1)}USD "
                    f"{tail(r)}", True)


def health(ws: Path, r: dict, label: str) -> int:
    so = r.get("structured_output")
    if r.get("is_error") or not isinstance(so, dict) or not so.get("hosts_total"):
        return failed(ws, label, "morning", ["no host was read" if isinstance(so, dict) else "no structured output"], r)
    rep = ws / "reports"
    rep.mkdir(exist_ok=True)
    (rep / f"morning-{label}.md").write_text(f"# Northstar at 7 a.m., {label}: {so.get('status')}\n\n" +
                                             "\n".join(f"- {x}" for x in so.get("lines") or []) + "\n")
    return beat(ws, f"{label} morning OK status={so.get('status')} hosts={so.get('hosts_running')}/{so.get('hosts_total')} "
                    f"{tail(r)}", True)


def list_issues(ws: Path) -> int:
    rows = [front(p.read_text()) for p in sorted((ws / "issues").glob("SEC-*.md"))] if (ws / "issues").exists() else []
    print(f"{'ID':<13} {'CHECK':<14} {'RESOURCE':<24} {'PORT':<5} {'SEV':<7} {'NIGHTS':<6} STATUS")
    for m in rows:
        print(f"{m.get('id',''):<13} {m.get('check',''):<14} {m.get('resource',''):<24} {m.get('port',''):<5} "
              f"{m.get('severity',''):<7} {m.get('nights_seen',''):<6} {m.get('status','')}")
    return 0


def main(argv=None, ws: Path = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ws = ws or Path(__file__).resolve().parent.parent
    if not argv:
        print(__doc__)
        return 2
    mode = argv[0]
    if mode == "list":
        return list_issues(ws)
    if mode == "fail":
        kind, label, reason = argv[1], argv[2], " ".join(argv[3:])
        return beat(ws, f'{label} {kind} FAILED reason="{reason[:200]}" cost=0.00USD (no run)', False)
    r = json.loads(Path(argv[1]).read_text() or "{}")
    label = argv[2]
    if mode == "file":
        so = r.get("structured_output") or {}
        new, open_count = file_findings(ws, so.get("findings") or [], label)
        return 0
    return {"security": security, "cost": cost, "health": health}[mode](ws, r, label)


if __name__ == "__main__":
    sys.exit(main())
