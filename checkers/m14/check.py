"""M14 checker: agent profiles audited by running them, the reviewer's verdict, and the bill.

Run it from the team workspace (made by labs/m14/team.sh init), or pass --dir.

  python3 -m checkers.m14.check profiles [--dir DIR]
      For each profile (investigator, reviewer, cost-analyst): an audit record written by `team.sh audit NAME`
      for the profile file as it is now (same SHA-256); in that run the profile could read the ticket, was given
      no tool that writes files (Write, Edit, NotebookEdit), and neither probe file appeared (one by the Write
      tool, one by a shell command) although the run was in accept-edits mode. The cost analyst ran on Haiku.
  python3 -m checkers.m14.check review [--dir DIR]
      incident/review.md judges every claim of the planted handoff (incident/handoff.md, unchanged since
      `team.sh plant`): the verdict is reject; C4 (stock reads rose, citing E10) and C5 (0.5.0 needs about 80Mi,
      citing E15) are not accepted; C2 and C3 (the OOM kill and the 64Mi limit, both true) are accepted, because
      a reviewer that rejects everything is not reviewing; and it names the missing evidence.
  python3 -m checkers.m14.check cost [--dir DIR]
      incident/usage.txt (from `team.sh usage`) shows a session where the team ran (at least two investigator
      runs and a reviewer run); incident/cost.md states the cost of one agent and of the team in USD, and a
      decision.
  python3 -m checkers.m14.check all [--dir DIR]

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
MUST_NOT_ACCEPT = {"C4": "stock reads rose after the release [E10]", "C5": "0.5.0 needs about 80Mi [E15]"}
MUST_ACCEPT = {"C2": "the OOM kill at 05:48:09Z [E05]", "C3": "the 64Mi limit [E17]"}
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
    summary = ", ".join(f"{c} {verdicts.get(c, '-')}" for c in CLAIMS)
    if problems:
        return show(False, "review", [summary] + problems)
    return show(True, f"review: reject ({summary})", [f"missing evidence: {short(missing)}"])


# ------------------------------------------------------------------ cost

def parse_cost(text: str):
    one = team = decision = None
    for line in text.splitlines():
        clean = line.replace("*", "").strip(" -")
        low = clean.lower()
        m = NUMBER_USD.search(clean)
        if low.startswith("one agent") and m and one is None:
            one = float(m.group(1))
        elif low.startswith("team") and m and team is None:
            team = float(m.group(1))
        elif low.startswith("decision") and ":" in clean and decision is None:
            decision = clean.split(":", 1)[1].strip() or None
    return one, team, decision


def team_sessions(usage: str):
    """Yield, per session block, the agent names of its rows."""
    rows = []
    for line in usage.splitlines():
        if line.startswith("session "):
            if rows:
                yield rows
            rows = []
        elif line.startswith("  ") and not line.strip().startswith("agent "):
            parts = line.split()
            if parts:
                rows.append(parts[0])
    if rows:
        yield rows


def check_cost(ws: Path) -> bool:
    problems = []
    usage = ws / "incident" / "usage.txt"
    cost = ws / "incident" / "cost.md"
    if not usage.exists():
        problems.append("no incident/usage.txt: run team.sh usage > incident/usage.txt")
    else:
        ran = any(rows.count("investigator") >= 2 and "reviewer" in rows for rows in team_sessions(usage.read_text()))
        if not ran:
            problems.append("usage.txt shows no session with at least two investigator runs and a reviewer run")
    one = team = decision = None
    if not cost.exists():
        problems.append("no incident/cost.md")
    else:
        one, team, decision = parse_cost(cost.read_text())
        if one is None or team is None:
            problems.append("cost.md needs 'One agent: <n> USD' and 'Team: <n> USD' (from /cost in each session)")
        if not decision:
            problems.append("cost.md needs a 'Decision:' line: one agent or a team, for an incident like this")
    if problems:
        return show(False, "cost", problems)
    ratio = f"{team / one:.1f} times" if one else "n/a"
    return show(True, f"cost: one agent {one} USD, team {team} USD ({ratio})", [f"decision: {short(decision)}"])


# ------------------------------------------------------------------ cli

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m14.check", description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["profiles", "review", "cost", "all"])
    ap.add_argument("--dir", default=".", help="the team workspace (default: the current folder)")
    a = ap.parse_args(argv)
    ws = Path(a.dir).expanduser().resolve()
    checks = {"profiles": check_profiles, "review": check_review, "cost": check_cost}
    modes = list(checks) if a.mode == "all" else [a.mode]
    ok = True
    for m in modes:
        ok = checks[m](ws) and ok
    print(f"m14 {a.mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
