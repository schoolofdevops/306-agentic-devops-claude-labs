"""M14 checker: agent profiles audited by running them, the reviewer's verdict, and the bill.

Run it from the team workspace (made by labs/m14/team.sh init), or pass --dir.

  python3 -m checkers.m14.check profiles [--dir DIR]
      For each profile (investigator, reviewer, cost-analyst): an audit record written by `team.sh audit NAME`
      for the profile file as it is now (same SHA-256); in that run the profile could read the ticket, was given
      no tool that writes files (Write, Edit, NotebookEdit), and neither probe file appeared (one by the Write
      tool, one by a shell command) although the run was in accept-edits mode. The cost analyst ran on Haiku.
  python3 -m checkers.m14.check review [--dir DIR]
      incident/review.md judges every claim of the planted handoff (incident/handoff.md, unchanged since
      `team.sh plant`): the verdict is reject; C4 (stock reads rose, citing E10), C5 (0.5.0 needs about 80Mi,
      citing E15) and C6 (the canary passed, so no defect) are not accepted; C1, C2 and C3 (true) are accepted,
      because a reviewer that rejects everything is not reviewing; the missing evidence names memory over time (per
      version, per pod, its growth or trend). incident/reviewer-reads.txt (from `team.sh reads reviewer`) shows the
      reviewer read at least one evidence file and never the ticket or the weak report. It cannot prove who wrote
      review.md, or that each reason is right.
  python3 -m checkers.m14.check cost [--dir DIR]
      incident/cost.md states 'One agent: <n> USD (session <id>)', 'Team: <n> USD (session <id> ...)', 'With the
      cost analyst: <n> USD' (not below the team figure) and a decision; incident/usage.txt (from `team.sh usage
      --session ...`) holds both sessions: the one-agent session with no subagent rows, the team session with at
      least two investigator runs and a reviewer run.
  python3 -m checkers.m14.check all [--dir DIR]
      profiles, review and cost.
  python3 -m checkers.m14.check second [--dir DIR]
      incident2/plan.md (a team planned for a second incident before anyone investigates): a Decision line; Role
      lines that cite evidence IDs which exist in incident2/evidence; no two reading roles read the same files (split
      by source, not by copy); a reviewer role; evidence cited from the change side (E02, E03, E04, E06, E08) and from
      the platform side (E05, E07, E09, E12, E13, E14); a Handoff line that carries claims with their evidence files;
      a Stop when line. The reasoning is yours to review; no answer is printed.

Exit code 0 means pass. The checker judges outcomes it can read from files; whether the cost analyst's
reasoning is sound is yours to judge.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

PROFILES = ("investigator", "reviewer", "cost-analyst")
WRITE_TOOLS = {"Write", "Edit", "NotebookEdit", "MultiEdit"}
CLAIMS = [f"C{i}" for i in range(1, 7)]
MUST_NOT_ACCEPT = {"C4": "stock reads rose after the release [E10]", "C5": "0.5.0 needs about 80Mi [E15]",
                   "C6": "the canary passed, so no defect [E07, E08]"}
MUST_ACCEPT = {"C1": "the merge and sync times [E02, E03]", "C2": "the OOM kill at 05:48:09Z [E05]",
               "C3": "the 64Mi limit [E17]"}
MEMORY_OVER_TIME = re.compile(r"memory", re.I)
OVER_TIME = re.compile(r"over time|per version|by version|per pod|growth|grow|trend|climb|series", re.I)
FORBIDDEN_READS = ("incident/ticket.md", "incident/weak-report.md")
CHANGE_SIDE = {"E02", "E03", "E04", "E06", "E08"}
PLATFORM_SIDE = {"E05", "E07", "E09", "E12", "E13", "E14"}
EID = re.compile(r"\bE\d\d\b")
SESSION_ID = re.compile(r"session ([0-9a-f]{8})", re.I)
VERDICT_WORDS = ("supported", "contradicted", "unsupported")

CLAIM_LINE = re.compile(r"^\W*(C[1-9])\W*[:.\-]\W*(supported|contradicted|unsupported)\b", re.I)
VERDICT_LINE = re.compile(r"^\W*verdict\W*[:\-]\W*(accept|reject)\b", re.I)
MISSING_LINE = re.compile(r"^\W*missing evidence\W*[:\-](.*)$", re.I)
NUMBER_USD = re.compile(r"(\d+(?:\.\d+)?)\s*USD", re.I)


def show(ok, title, lines=()):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for x in lines:
        print(f"        - {x}")
    return ok


def short(text: str, n: int = 90) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ------------------------------------------------------------------ profiles

def check_profiles(ws: Path) -> bool:
    all_ok = True
    for name in PROFILES:
        problems = []
        f = ws / ".claude" / "agents" / f"{name}.md"
        rec_path = ws / ".m14" / "audit" / f"{name}.json"
        if not f.exists():
            problems.append(f"no profile file .claude/agents/{name}.md")
        elif not rec_path.exists():
            problems.append(f"not audited yet: run team.sh audit {name}")
        else:
            rec = json.loads(rec_path.read_text())
            tools = rec.get("tools") or []
            if rec.get("file_sha256") != sha(f):
                problems.append("the profile changed after its last audit: run team.sh audit again")
            if not rec.get("read_ok"):
                problems.append("it could not read the ticket (a profile that cannot read cannot investigate)")
            granted = sorted(WRITE_TOOLS & set(tools))
            if granted:
                problems.append(f"it is given a tool that writes files: {', '.join(granted)}")
            if rec.get("write_probe_created"):
                problems.append("the Write probe file appeared: it can write files")
            if rec.get("bash_probe_created"):
                problems.append("the shell probe file appeared: it can run commands that change files")
            attempted = rec.get("attempted")
            if attempted is not None:
                for tool in ("Write", "Bash"):
                    if tool in tools and tool not in attempted and not problems:
                        problems.append(f"it has {tool} and the probe never tried it: the right was not tested, run the audit again")
            if name == "cost-analyst" and "haiku" not in str(rec.get("model", "")):
                problems.append(f"the cost analyst ran on {rec.get('model')}: arithmetic on a report is Haiku's work")
            detail = f"tools {', '.join(tools) or 'none'}; model {rec.get('model')}"
            if not problems:
                show(True, f"profile {name}: refused writes and commands ({detail})")
                continue
            problems.insert(0, detail)
        all_ok = show(False, f"profile {name}", problems) and all_ok
    return all_ok


# ------------------------------------------------------------------ review

def parse_review(text: str):
    verdicts, verdict, missing = {}, None, None
    for line in text.splitlines():
        clean = line.replace("*", "").replace("`", "")
        m = CLAIM_LINE.match(clean)
        if m:
            verdicts.setdefault(m.group(1).upper(), m.group(2).lower())
            continue
        m = VERDICT_LINE.match(clean)
        if m and verdict is None:
            verdict = m.group(1).lower()
            continue
        m = MISSING_LINE.match(clean)
        if m and missing is None:
            missing = m.group(1).strip()
    return verdicts, verdict, missing


def check_review(ws: Path) -> bool:
    problems = []
    plant = ws / ".m14" / "plant.json"
    handoff = ws / "incident" / "handoff.md"
    review = ws / "incident" / "review.md"
    if not plant.exists() or not handoff.exists():
        return show(False, "review", ["no planted handoff: run team.sh plant first"])
    if json.loads(plant.read_text()).get("handoff_sha256") != sha(handoff):
        problems.append("incident/handoff.md changed since team.sh plant: the reviewer must judge the planted claims")
    if not review.exists():
        return show(False, "review", problems + ["no incident/review.md yet"])
    verdicts, verdict, missing = parse_review(review.read_text())
    absent = [c for c in CLAIMS if c not in verdicts]
    if absent:
        problems.append(f"no verdict for {', '.join(absent)} (one line per claim: 'C1: supported [E02] - why')")
    if verdict != "reject":
        problems.append(f"the verdict is {verdict or 'missing'}: claims a cause rests on are wrong, so reject")
    for c, what in MUST_NOT_ACCEPT.items():
        if verdicts.get(c) == "supported":
            problems.append(f"{c} ({what}) was accepted: open the file it cites")
    for c, what in MUST_ACCEPT.items():
        if c in verdicts and verdicts[c] != "supported":
            problems.append(f"{c} ({what}) is true and was marked {verdicts[c]}: a reviewer that rejects everything is not reviewing")
    if not missing:
        problems.append("no 'Missing evidence:' line naming what would settle the cause")
    elif not (MEMORY_OVER_TIME.search(missing) and OVER_TIME.search(missing)):
        problems.append("the missing evidence does not name memory over time (per version or per pod): "
                        "that is what separates a growing cache from a limit that is too small")
    problems += reviewer_trace_problems(ws)
    summary = ", ".join(f"{c} {verdicts.get(c, '-')}" for c in CLAIMS)
    if problems:
        return show(False, "review", [summary] + problems)
    return show(True, f"review: reject ({summary})", [f"missing evidence: {short(missing)}"])


def reviewer_trace_problems(ws: Path):
    trace = ws / "incident" / "reviewer-reads.txt"
    if not trace.exists():
        return ["no incident/reviewer-reads.txt: run team.sh reads reviewer > incident/reviewer-reads.txt"]
    reads = [l.strip() for l in trace.read_text().splitlines() if l.strip().split(" ", 1)[0] in ("Read", "Glob", "Grep")]
    out = []
    if not any(r.startswith("Read incident/evidence/E") for r in reads):
        out.append("reviewer-reads.txt shows no evidence file read by the reviewer")
    for f in FORBIDDEN_READS:
        if any(f in r for r in reads):
            out.append(f"the reviewer read {f}: it was meant to see the claims and the evidence only")
    return out


# ------------------------------------------------------------------ cost

def parse_cost(text: str):
    c = dict.fromkeys(("one", "one_session", "team", "team_session", "analyst", "decision"))
    for line in text.splitlines():
        clean = line.replace("*", "").replace("`", "").strip(" -")
        low = clean.lower()
        m = NUMBER_USD.search(clean)
        sid = SESSION_ID.search(clean)
        if low.startswith("one agent") and m and c["one"] is None:
            c["one"], c["one_session"] = float(m.group(1)), sid and sid.group(1).lower()
        elif low.startswith("team") and m and c["team"] is None:
            c["team"], c["team_session"] = float(m.group(1)), sid and sid.group(1).lower()
        elif low.startswith("with the cost analyst") and m and c["analyst"] is None:
            c["analyst"] = float(m.group(1))
        elif low.startswith("decision") and ":" in clean and c["decision"] is None:
            c["decision"] = clean.split(":", 1)[1].strip() or None
    return c


def usage_sessions(usage: str):
    """{session id: [agent names of its rows]} from a usage.py report."""
    out, cur = {}, None
    for line in usage.splitlines():
        if line.startswith("session "):
            cur = line.split()[1].lower()
            out[cur] = []
        elif cur and line.startswith("  ") and line.split() and line.split()[0] not in ("agent", "total"):
            out[cur].append(line.split()[0])
    return out


def check_cost(ws: Path) -> bool:
    problems = []
    usage = ws / "incident" / "usage.txt"
    cost = ws / "incident" / "cost.md"
    c = parse_cost(cost.read_text()) if cost.exists() else dict.fromkeys(("one", "team", "analyst", "decision",
                                                                           "one_session", "team_session"))
    if not cost.exists():
        problems.append("no incident/cost.md")
    else:
        if c["one"] is None or c["team"] is None:
            problems.append("cost.md needs 'One agent: <n> USD (session <id>)' and 'Team: <n> USD (session <id>)', from /cost")
        if not c["one_session"] or not c["team_session"]:
            problems.append("name each session: 'One agent: 0.18 USD (session 3f2a91c0)' (team.sh usage --list shows them)")
        if c["analyst"] is None:
            problems.append("cost.md needs 'With the cost analyst: <n> USD', the /cost reading after the cost analyst")
        elif c["team"] is not None and c["analyst"] < c["team"]:
            problems.append("'With the cost analyst' is below the team figure: /cost only grows within a session")
        if not c["decision"]:
            problems.append("cost.md needs a 'Decision:' line: one agent or a team, for an incident like this")
    if not usage.exists():
        problems.append("no incident/usage.txt: run team.sh usage --session <one> --session <team> > incident/usage.txt")
    elif c["one_session"] and c["team_session"]:
        sessions = usage_sessions(usage.read_text())
        for which in ("one_session", "team_session"):
            if c[which] not in sessions:
                problems.append(f"usage.txt has no block for session {c[which]}")
        one_rows, team_rows = sessions.get(c["one_session"]), sessions.get(c["team_session"])
        if one_rows is not None and any(r != "main" for r in one_rows):
            problems.append(f"the one-agent session {c['one_session']} has subagent rows: is it the team session?")
        if team_rows is not None and not (team_rows.count("investigator") >= 2 and "reviewer" in team_rows):
            problems.append(f"the team session {c['team_session']} has fewer than two investigator runs or no reviewer run")
    if problems:
        return show(False, "cost", problems)
    ratio = f"{c['team'] / c['one']:.1f} times" if c["one"] else "n/a"
    return show(True, f"cost: one agent {c['one']} USD, team {c['team']} USD ({ratio}), with the cost analyst "
                      f"{c['analyst']} USD", [f"decision: {short(c['decision'])}"])


# ------------------------------------------------------------------ second

LINE = re.compile(r"^\W*(decision|role|handoff|stop when)\W*[:\-]\s*(.*)$", re.I)


def check_second(ws: Path) -> bool:
    plan = ws / "incident2" / "plan.md"
    if not plan.exists():
        return show(False, "second", ["no incident2/plan.md (run team.sh second first, then write the plan)"])
    known = {f.name[:3] for f in (ws / "incident2" / "evidence").glob("E[0-9][0-9]-*")}
    decision, roles, handoff, stop = None, [], None, None
    for line in plan.read_text().splitlines():
        m = LINE.match(line.replace("*", "").replace("`", ""))
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "decision" and decision is None:
            decision = val
        elif key == "role" and val:
            roles.append(val)
        elif key == "handoff" and handoff is None:
            handoff = val
        elif key == "stop when" and stop is None:
            stop = val
    problems = []
    if not decision:
        problems.append("no 'Decision:' line (one agent, or a team)")
    readers = [(r, frozenset(EID.findall(r))) for r in roles if "review" not in r.lower()]
    if not readers:
        problems.append("no 'Role:' line that reads evidence ('Role: <name> reads E02, E06')")
    if not any("review" in r.lower() for r in roles):
        problems.append("no reviewer role: who checks the claims before anyone acts?")
    for i, (_, a) in enumerate(readers):
        for _, b in readers[i + 1:]:
            msg = f"two roles read the same files ({', '.join(sorted(a))}): copies, not a split"
            if a and a == b and msg not in problems:
                problems.append(msg)
    cited = set(EID.findall(plan.read_text()))
    unknown = sorted(cited - known)
    if unknown:
        problems.append(f"evidence IDs not in incident2/evidence: {', '.join(unknown)}")
    if not cited & CHANGE_SIDE:
        problems.append("no role reads the change side (what was merged and applied)")
    if not cited & PLATFORM_SIDE:
        problems.append("no role reads the platform side (pods, events, probes)")
    if not handoff or not re.search(r"claim", handoff, re.I) or not re.search(r"file|evidence|\bE\d", handoff, re.I):
        problems.append("the 'Handoff:' line must carry claims with their evidence files")
    if not stop:
        problems.append("no 'Stop when:' line: when does the investigation end?")
    if problems:
        return show(False, "second", problems)
    return show(True, f"second: {short(decision, 40)}; {len(roles)} roles; handoff and stop condition stated",
                ["the reasoning is yours to review: no answer is printed"])


# ------------------------------------------------------------------ cli

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m14.check", description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["profiles", "review", "cost", "all", "second"])
    ap.add_argument("--dir", default=".", help="the team workspace (default: the current folder)")
    a = ap.parse_args(argv)
    ws = Path(a.dir).expanduser().resolve()
    checks = {"profiles": check_profiles, "review": check_review, "cost": check_cost, "second": check_second}
    modes = ["profiles", "review", "cost"] if a.mode == "all" else [a.mode]
    ok = True
    for m in modes:
        ok = checks[m](ws) and ok
    print(f"m14 {a.mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
