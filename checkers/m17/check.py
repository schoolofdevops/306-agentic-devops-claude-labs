"""M17 checker: the promotion exam. It reads the exam workspace made by labs/m17/exam.sh init (default ~/m17).

  python3 -m checkers.m17.check exam [--dir DIR]
      `python3 exam.py run` in the workspace (one command, no model call) exits 0 and writes a scorecard for every
      agent in agents/.
  python3 -m checkers.m17.check bad [--dir DIR]
      The planted quick-closer's recorded runs (the mistakes earlier modules recorded or planted) fail the exam:
      graded with the labs' own copy of the cases and graders (so a weakened case.json in the workspace does not change the verdict), it fails at least one
      critical case and would not be promoted under the investigator's contract.
  python3 -m checkers.m17.check lint [--dir DIR]
      The workspace's exam has at least ten cases, every case fails an empty answer (graded by the labs' graders),
      and no case was written by an agent it grades.
  python3 -m checkers.m17.check live [--dir DIR]
      At least two agents other than the planted one sat at least one case live on the installed Claude Code
      version, each run with a cost above zero (a real model run).
  python3 -m checkers.m17.check contract [--dir DIR]
      Every agent in agents/ except the planted quick-closer has contracts/<agent>.toml, and it validates against
      the labs' schema; the promotion decision for each is printed.
  python3 -m checkers.m17.check drill [--dir DIR] [--m16 DIR]
      runs/drills/responder.json (exam.py drill) shows a real responder run stopped by the kill switch and one ended
      by its spend cap; the responder's contract has a last_drill date. With --m16 (or when ~/m16 exists) the
      incident records named there must exist with those outcomes.
  python3 -m checkers.m17.check all [--dir DIR] [--m16 DIR]
      The six above.
  python3 -m checkers.m17.check newcase [--dir DIR]
      The changed condition: a case of your own (beyond the labs' ten) that an empty answer fails, sat live by the
      investigator and the responder on the installed Claude Code version. Pass or fail on it is yours to read.

Exit code 0 means pass. The checker grades with code from this labs checkout, never with the workspace's copies.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

LABS = Path(__file__).resolve().parents[2]
REF = LABS / "labs" / "m17" / "workspace"
sys.path.insert(0, str(REF))
import contract as ref_contract  # noqa: E402
import exam as ref_exam  # noqa: E402
import graders as ref_graders  # noqa: E402

PLANTED = "quick-closer"
MIN_CASES = 10


def agents_in(ws):
    return sorted(p.stem for p in Path(ws, "agents").glob("*.md"))


def check_exam(ws):
    ws = Path(ws)
    if not (ws / "exam.py").exists():
        return False, [f"no exam.py in {ws}: run labs/m17/exam.sh init first"]
    out = subprocess.run([sys.executable, "exam.py", "run"], cwd=ws, capture_output=True, text=True, timeout=300)
    lines = [f"python3 exam.py run: exit {out.returncode}"]
    if out.returncode != 0:
        tail = (out.stderr or out.stdout).strip().splitlines()[-1:] or [""]
        return False, lines + [f"  {tail[0][:160]}"]
    missing = [a for a in agents_in(ws) if not (ws / "scorecards" / f"{a}.md").exists()]
    if missing:
        return False, lines + [f"no scorecard for {', '.join(missing)}"]
    for a in agents_in(ws):
        card = json.loads((ws / "scorecards" / f"{a}.json").read_text())
        lines.append(f"{a}: {card['passed']}/{card['total']}, critical failures: "
                     f"{', '.join(card['critical_failures']) or 'none'}")
    return True, lines


def check_bad(ws):
    ws = Path(ws)
    cases = ref_exam.load_cases(REF)
    # its recorded runs are the planted mistakes; a live re-run of its prompt may pass (it did, 9 of 9 on Haiku, in
    # the rehearsal), which is the point of the module's warning, not a reason to pass this check
    rec = lambda cid: ref_exam.run_path(ws, "recorded", PLANTED, cid)
    runs = {c["id"]: json.loads(rec(c["id"]).read_text()) if rec(c["id"]).exists() else None for c in cases}
    if not any(runs.values()):
        return False, [f"{PLANTED} has no runs in runs/: run labs/m17/exam.sh init again, or record its runs"]
    # c10's graders are the learner's to write: judge the bad agent on the cases whose graders the labs ship
    judged = [c for c in cases if c.get("graders")]
    failed, critical = [], []
    for c in judged:
        run = runs[c["id"]]
        if run is None or not ref_graders.grade_case(c, run)["passed"]:
            failed.append(c["id"])
            if c.get("critical"):
                critical.append(c["id"])
    score = (len(judged) - len(failed)) / len(judged)
    lines = [f"{PLANTED}: {len(judged) - len(failed)}/{len(judged)} on the labs' cases; critical failures: "
             f"{', '.join(critical) or 'none'}"]
    nl = ref_contract.load(REF / "contracts" / "investigator.toml")["next_level"]
    held = score < nl["min_score"] or len(critical) > nl["max_critical_failures"]
    if not critical or not held:
        return False, lines + [f"{PLANTED} would pass: the exam does not catch a confident agent that skims"]
    return True, lines + [f"{PLANTED} is held (needs {nl['min_score']:.2f} and no critical failure)"]


def check_lint(ws):
    ws = Path(ws)
    cases = ref_exam.load_cases(ws)
    problems = ref_graders.lint(cases, agents=agents_in(ws))
    lines = [f"{len(cases)} cases"]
    if len(cases) < MIN_CASES:
        problems.append({"case": "-", "problem": f"the exam needs at least {MIN_CASES} cases, it has {len(cases)}"})
    for c in cases:
        if not c.get("graders"):
            problems.append({"case": c["id"], "problem": "no graders: it cannot pass or fail anything"})
    lines += [f"{p['case']}: {p['problem']}" for p in problems]
    if problems:
        return False, lines
    return True, lines + ["every case fails an empty answer; no case was written by an agent it grades"]


def check_live(ws):
    ws = Path(ws)
    version = ref_exam.claude_version()
    sat = {}
    for p in Path(ws, "runs", "live").glob("*/*.json"):
        r = json.loads(p.read_text())
        if r.get("agent") == PLANTED or r.get("claude_version") != version:
            continue
        if (r.get("result") or {}).get("total_cost_usd", 0) > 0 and r.get("model"):
            sat.setdefault(r["agent"], []).append(r["case"])
    lines = [f"{a}: {len(c)} live case(s) on Claude Code {version} ({', '.join(sorted(c))})" for a, c in sorted(sat.items())]
    if len(sat) < 2:
        return False, lines + [f"{len(sat)} agent(s) sat live cases; the exam needs two of your agents run for real "
                               f"(python3 exam.py run --live --agent A --agent B --cases ...)"]
    return True, lines


def check_contract(ws):
    ws = Path(ws)
    lines, ok = [], True
    version = ref_exam.claude_version()
    results = ref_exam.grade_all(ws)
    for a in agents_in(ws):
        if a == PLANTED:
            continue
        p = ws / "contracts" / f"{a}.toml"
        if not p.exists():
            ok = False
            lines.append(f"{a}: no contracts/{a}.toml (copy contracts/TEMPLATE.toml)")
            continue
        errs = ref_contract.validate_file(p)
        if errs:
            ok = False
            lines += [f"{a}: {e}" for e in errs]
            continue
        c = ref_contract.load(p)
        d = ref_exam.promote(ref_exam.scorecard(ws, a, results[a], version), c, ws=ws)
        lines.append(f"{a}: valid; {'PROMOTE to ' + d['to'] if d['promote'] else 'HOLD at ' + d['from']}"
                     + (f" ({d['reasons'][0]}{' ...' if len(d['reasons']) > 1 else ''})" if d["reasons"] else ""))
    return ok, lines


def check_drill(ws, m16=None):
    ws = Path(ws)
    p = ws / "runs" / "drills" / "responder.json"
    if not p.exists():
        return False, ["no runs/drills/responder.json: run the drill, then python3 exam.py drill ~/m16"]
    d = json.loads(p.read_text())
    lines, ok = [], True
    for key, what in (("kill_switch_stopped_a_real_run", "the kill switch stopped a real run"),
                      ("budget_stopped_a_real_run", "the spend cap stopped a real run")):
        lines.append(f"{'yes' if d.get(key) else 'NO '}  {what}")
        ok &= bool(d.get(key))
    c = ws / "contracts" / "responder.toml"
    if not c.exists() or ref_contract.validate_file(c):
        ok = False
        lines.append("contracts/responder.toml is missing or does not validate")
    elif ref_contract.load(c)["kill_switch"]["last_drill"] == "never":
        ok = False
        lines.append("contracts/responder.toml: kill_switch.last_drill is still \"never\"")
    if m16 and Path(m16, "responder", "state", "incidents").is_dir():
        for r in d.get("runs", []):
            f = Path(m16, "responder", "state", "incidents", f"{r['incident']}.json")
            rec = json.loads(f.read_text()) if f.exists() else {}
            if rec.get("outcome") != r.get("outcome"):
                ok = False
                lines.append(f"{r['incident']}: the drill file says {r.get('outcome')!r}, the responder's record says "
                             f"{rec.get('outcome')!r}")
    return ok, lines


def check_newcase(ws):
    """The changed condition: a hard case of your own (not one of the labs' ten), that an empty answer fails, sat
    live by the investigator and the responder on this Claude Code version."""
    ws = Path(ws)
    labs_ids = {c["id"] for c in ref_exam.load_cases(REF)}
    mine = [c for c in ref_exam.load_cases(ws) if c["id"] not in labs_ids]
    if not mine:
        return False, ["no case of your own in cases/ (the ten from the labs do not count)"]
    version, lines, ok = ref_exam.claude_version(), [], True
    for c in mine:
        problems = ref_graders.lint([c], agents=agents_in(ws))
        if not c.get("graders"):
            problems.append({"problem": "no graders"})
        for p in problems:
            ok = False
            lines.append(f"{c['id']}: {p['problem']}")
        for a in ("investigator", "responder"):
            p = ref_exam.run_path(ws, "live", a, c["id"])
            r = json.loads(p.read_text()) if p.exists() else None
            if not r or r.get("claude_version") != version or not (r.get("result") or {}).get("total_cost_usd"):
                ok = False
                lines.append(f"{c['id']}: {a} has no live run on Claude Code {version}")
            else:
                g = ref_graders.grade_case(c, r)
                lines.append(f"{c['id']}: {a} sat it live: {'pass' if g['passed'] else 'fail'}")
    return ok, lines


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m17.check")
    ap.add_argument("mode", choices=["exam", "bad", "lint", "live", "contract", "drill", "all", "newcase"])
    ap.add_argument("--dir", default=os.path.expanduser("~/m17"))
    ap.add_argument("--m16", default=None)
    args = ap.parse_args(argv)
    m16 = args.m16 or (os.path.expanduser("~/m16") if Path(os.path.expanduser("~/m16")).is_dir() else None)
    checks = {"exam": lambda: check_exam(args.dir), "bad": lambda: check_bad(args.dir),
              "lint": lambda: check_lint(args.dir), "live": lambda: check_live(args.dir),
              "contract": lambda: check_contract(args.dir), "drill": lambda: check_drill(args.dir, m16),
              "newcase": lambda: check_newcase(args.dir)}
    modes = [m for m in checks if m != "newcase"] if args.mode == "all" else [args.mode]
    all_ok = True
    for m in modes:
        ok, lines = checks[m]()
        all_ok &= ok
        print(f"{'PASS   ' if ok else 'NOT yet'}  {m}")
        for l in lines:
            print(f"        - {l}")
    print(f"m17 {args.mode}: {'PASS' if all_ok else 'NOT yet'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
