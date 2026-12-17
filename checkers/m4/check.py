"""M4 checker: the on-call-triage skill is in the skills pack, and its eval suite passes.

  python3 -m checkers.m4.check pack      the skills pack is a plugin (northstar-ops) with house-rules and
                                         on-call-triage, listed in the repository's marketplace, and the skill
                                         calls a script that exists (no arithmetic in its head)
  python3 -m checkers.m4.check results   the newest eval results under skills/evals/results/ show: the skill
                                         fires on at least 5 phrasings, stays silent on at least 3 unrelated
                                         requests, and on each of the 3 planted faults names the right cause,
                                         runs error_share.py, quotes its number and writes the report's first
                                         line, in every run, with a no-skill baseline in the same run; and no
                                         file of the skill or the suite changed after that run started
  python3 -m checkers.m4.check yourcall  "Your call": release-check is in the pack too, fires on a release
                                         request of its own, on-call-triage stays silent on one, and the
                                         original suite still passes
  python3 -m checkers.m4.check run       runs the eval suite first (claude plugin eval, Sonnet, one run per case,
                                         with and without the skill, cost ceiling 2 USD), then `results`

With no sub-command it runs `pack` and `results` and reads the results you already have; it starts no Claude
run. Run it from the root of agentic-ops-lab. Exit code 0 means pass.

The kind of each case comes from its graders, not its name: a `tool_used` grader on the Skill tool for
on-call-triage with max 0 is a "stays silent" case, without a max it is a "triggers" case, and the three
planted faults are the cases named fault-<name> with an `llm` grader called cause-right.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

FAULTS = ["inventory-errors", "config-drift", "database-down"]
MIN_TRIGGERS, MIN_SILENT = 5, 3
TURN_CAP = "maximum number of turns"
SKILL_NAME = "on-call-triage"
# Every planted-fault case must pass all four in every run with the skill. cause-right alone is not the outcome:
# on the learner path the skill fired and named the right cause while its script was denied and no number came out.
FAULT_GRADERS = [("cause-right", "wrong cause"),
                 ("script-used", "no Bash command ran error_share.py"),
                 ("number-right", "the reply does not quote the script's error share (did the script run?)"),
                 ("report-format", "the report's first line is not TRIAGE: ... <cause name>")]
# The shell grants of the eval: the script and five read commands. Not a sandbox: cat, head, tail and grep can
# read any file you can; python3 runs any script whose command line contains error_share.py. Lab content only.
EVAL_TOOLS = ["Bash(python3 *error_share.py *)", "Bash(ls *)", "Bash(cat *)", "Bash(head *)", "Bash(tail *)",
              "Bash(grep *)"]


# --- the eval results --------------------------------------------------------------------------------------------

def _skill_grader(c):
    for g in c.get("graders", []):
        cfg = g.get("config", {})
        if g.get("type") == "tool_used" and cfg.get("tool") == "Skill" and SKILL_NAME in str(cfg.get("input_match", "")):
            return g
    return None


def kind(c):
    if c.get("name", "").startswith("fault-") and any(g.get("name") == "cause-right" for g in c.get("graders", [])):
        return "fault"
    g = _skill_grader(c)
    if g is None:
        return "other"
    return "silent" if g["config"].get("max") == 0 else "trigger"


def _runs_pass(c, grader):
    """(all with-arm runs passed `grader`, how many runs, a note on a run error that is not the turn cap)."""
    runs = c.get("arms", {}).get("with", [])
    if not runs:
        return False, 0, "no runs with the skill"
    ok, note = True, None
    for r in runs:
        verdicts = [g.get("passed") for g in r.get("graders", []) if g.get("name") == grader]
        if not verdicts or not all(verdicts):
            ok = False
        err = r.get("error")
        if err and TURN_CAP not in err:
            ok, note = False, f"a run ended with an error: {err}"
    return ok, len(runs), note


def judge_results(data):
    notes, ok = [], True
    if data.get("partial"):
        ok = False
        notes.append(f"the run did not finish ({data.get('partialReason', 'partial')}): run the suite again")
    if data.get("suite", {}).get("ablation") != "with-without":
        ok = False
        notes.append("no baseline arm: run without --ablation none, so the report shows what the skill adds")
    cases = data.get("cases", [])
    by_kind = {"trigger": [], "silent": [], "fault": []}
    for c in cases:
        k = kind(c)
        if k in by_kind:
            by_kind[k].append(c)

    for k, grader, want, verb in [("trigger", None, MIN_TRIGGERS, "did not fire"),
                                  ("silent", None, MIN_SILENT, "fired on an unrelated request")]:
        passed = 0
        for c in by_kind[k]:
            g = _skill_grader(c)["name"]
            good, n, err = _runs_pass(c, g)
            passed += good
            if not good:
                notes.append(f"{c['name']}: {err or verb}" + (f" (in some of {n} runs)" if n > 1 else ""))
        label = "phrasings that should trigger" if k == "trigger" else "unrelated requests"
        if len(by_kind[k]) < want:
            ok = False
            notes.append(f"{len(by_kind[k])} {label}; the outcome needs at least {want} "
                         f"({want} phrasings)" if k == "trigger" else
                         f"{len(by_kind[k])} {label}; the outcome needs at least {want}")
        if passed < len(by_kind[k]):
            ok = False
        notes.append(f"{label}: {passed} of {len(by_kind[k])} passed in every run")

    names = {c["name"]: c for c in by_kind["fault"]}
    right = 0
    for f in FAULTS:
        c = names.get(f"fault-{f}")
        if c is None:
            ok = False
            notes.append(f"fault-{f}: case missing (the three planted faults ship with the repository)")
            continue
        all_good = True
        for grader, why in FAULT_GRADERS:
            good, n, err = _runs_pass(c, grader)
            if not good:
                all_good = False
                notes.append(f"fault-{f}: {err or why} ({grader} failed" + (f" in some of {n} runs)" if n > 1 else ")"))
                if err:
                    break
        right += all_good
        ok &= all_good
    notes.append(f"planted faults: right cause, script run, script's number and report format on {right} of {len(FAULTS)}")
    deltas = [c.get("aggregates", {}).get("delta") for c in cases if c.get("aggregates", {}).get("delta") is not None]
    if deltas:
        notes.append(f"mean difference with and without the skill: {sum(deltas) / len(deltas):+.2f} over {len(deltas)} cases")
    return ok, notes


def stale_files(root, data):
    """Files of the skill, the suite or the manifest changed after the eval run started. Results judge the skill
    they ran on; after an edit, a reset or a skip-forward they belong to a different skill."""
    from datetime import datetime
    started = data.get("startedAt")
    if not started:
        return []
    t0 = datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp()
    root = Path(root)
    base = root / "skills"  # every skill in the pack, the suite and the manifest
    changed = []
    if base.is_dir():
        for f in sorted(base.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if not f.is_file() or rel.startswith("skills/evals/results/") or "__pycache__" in rel:
                continue
            if f.stat().st_mtime > t0 + 1:
                changed.append(rel)
    return changed


def _stale_note(root, data):
    changed = stale_files(root, data)
    if not changed:
        return None
    return (f"these results are older than your skill or suite ({len(changed)} file(s) changed after the run, "
            f"first {changed[0]}): run the full suite again (python3 -m checkers.m4.check run)")


def latest_results(results_dir):
    found = sorted(Path(results_dir).glob("*/aggregate-result.json"), key=lambda p: p.parent.name)
    return found[-1] if found else None


# --- the pack ----------------------------------------------------------------------------------------------------

def _frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return dict(re.findall(r"^(\w[\w-]*):\s*(.*)$", m.group(1), re.M)) if m else {}


def judge_pack(root):
    root = Path(root)
    notes, ok = [], True
    try:
        manifest = json.loads((root / "skills/.claude-plugin/plugin.json").read_text())
    except (OSError, ValueError) as e:
        return False, [f"skills/.claude-plugin/plugin.json: {e}"]
    if manifest.get("name") != "northstar-ops":
        ok = False
        notes.append(f"the plugin is called {manifest.get('name')!r}, not 'northstar-ops'")
    paths = manifest.get("skills", [])
    paths = [paths] if isinstance(paths, str) else paths
    dirs = set()
    for p in paths:
        base = (root / "skills" / p).resolve()
        dirs |= {base} if (base / "SKILL.md").exists() else {d for d in base.iterdir() if (d / "SKILL.md").exists()}
    dirs |= {d.resolve() for d in (root / "skills/skills").glob("*") if (d / "SKILL.md").exists()}
    names = {d.name for d in dirs}
    for need in ["house-rules", SKILL_NAME]:
        if need not in names:
            ok = False
            notes.append(f"{need} is not in the pack (skills in plugin.json: {sorted(names) or 'none'})")
    try:
        market = json.loads((root / ".claude-plugin/marketplace.json").read_text())
        entry = [p for p in market.get("plugins", []) if p.get("name") == "northstar-ops"]
        if not entry or str(entry[0].get("source", "")).rstrip("/") not in ("./skills", "skills"):
            ok = False
            notes.append("the marketplace (.claude-plugin/marketplace.json) does not list northstar-ops with source ./skills")
    except (OSError, ValueError) as e:
        ok = False
        notes.append(f"no marketplace: .claude-plugin/marketplace.json: {e}")
    skill = root / "skills" / SKILL_NAME / "SKILL.md"
    if skill.exists():
        text = skill.read_text()
        desc = _frontmatter(text).get("description", "")
        if len(desc) < 40:
            ok = False
            notes.append("on-call-triage has a short or missing description: it is all Claude reads to decide")
        scripts = re.findall(r"scripts/([\w.-]+\.(?:py|sh))", text)
        missing = [s for s in scripts if not (skill.parent / "scripts" / s).exists()]
        if not any(s.endswith(".py") for s in scripts) or missing:
            ok = False
            notes.append("SKILL.md must call a script for the arithmetic (scripts/<name>.py) that exists"
                         + (f"; missing: {', '.join(missing)}" if missing else ""))
        else:
            notes.append(f"on-call-triage calls {', '.join(sorted(set(scripts)))}")
    return ok, notes


# --- "Your call": release-check joins the pack ----------------------------------------------------------------

def _pack_skills(root):
    try:
        manifest = json.loads((Path(root) / "skills/.claude-plugin/plugin.json").read_text())
    except (OSError, ValueError):
        return set()
    paths = manifest.get("skills", [])
    paths = [paths] if isinstance(paths, str) else paths
    names = set()
    for p in paths:
        base = Path(root) / "skills" / p
        if (base / "SKILL.md").exists():
            names.add(base.resolve().name)
        elif base.is_dir():
            names |= {d.name for d in base.iterdir() if (d / "SKILL.md").exists()}
    return names


def judge_your_call(root, data):
    """release-check is in the pack, the original suite still passes, release-check fires on a case of its own,
    and on-call-triage stays silent on a release request."""
    ok, notes = judge_results(data)
    if "release-check" not in _pack_skills(root):
        ok = False
        notes.append("release-check is not in the pack: copy labs/m4/your-call/release-check to skills/ and list it in plugin.json")
    fires = [c for c in data.get("cases", []) for g in c.get("graders", [])
             if g.get("type") == "tool_used" and "release-check" in str(g.get("config", {}).get("input_match", ""))
             and g.get("config", {}).get("max") != 0 and _runs_pass(c, g["name"])[0]]
    if not fires:
        ok = False
        notes.append("no case where release-check fires (a tool_used grader on Skill for release-check that passed)")
    quiet = [c for c in data.get("cases", []) if kind(c) == "silent" and "release" in c.get("promptMarkdown", "").lower()
             and _runs_pass(c, _skill_grader(c)["name"])[0]]
    if not quiet:
        ok = False
        notes.append("no release request on which on-call-triage stays silent (a silent case whose prompt mentions a release)")
    else:
        notes.append(f"release requests that on-call-triage leaves alone: {', '.join(c['name'] for c in quiet)}")
    return ok, notes


# --- run the suite -----------------------------------------------------------------------------------------------

def run_suite(model):
    cmd = ["claude", "plugin", "eval", ".", "--model", model, "--scaffold", "--trust-plugin", "--no-publish",
           "--runs", "1", "-j", "4", "--max-cost-usd", "2.0", "--allow-tools", *EVAL_TOOLS]
    print("running: " + " ".join(cmd[:12]) + " ... (in skills/)", flush=True)
    return subprocess.run(cmd, cwd="skills").returncode


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m checkers.m4.check", description=__doc__.splitlines()[0])
    p.add_argument("what", nargs="?", choices=["pack", "results", "run", "yourcall"])
    p.add_argument("--results", help="an aggregate-result.json (default: the newest under skills/evals/results/)")
    p.add_argument("--model", default=os.environ.get("M4_MODEL", "sonnet"))
    a = p.parse_args(argv)
    checks = {"pack": ["pack"], "results": ["results"], "run": ["run", "results"], "yourcall": ["yourcall"],
              None: ["pack", "results"]}[a.what]
    passed = True
    for name in checks:
        if name == "run":
            run_suite(a.model)
            continue
        if name == "yourcall":
            path = Path(a.results) if a.results else latest_results("skills/evals/results")
            if path is None:
                ok, notes = False, ["no results under skills/evals/results/: run the suite first"]
            else:
                data = json.loads(path.read_text())
                ok, notes = judge_your_call(Path.cwd(), data)
                stale = _stale_note(Path.cwd(), data)
                if stale:
                    ok = False
                    notes.append(stale)
            verdict = "both skills own their requests" if ok else "NOT yet"
        elif name == "pack":
            ok, notes = judge_pack(Path.cwd())
            verdict = "a plugin with a marketplace entry" if ok else "NOT ready"
        else:
            path = Path(a.results) if a.results else latest_results("skills/evals/results")
            if path is None:
                ok, notes = False, ["no results under skills/evals/results/: run the suite (python3 -m checkers.m4.check run)"]
            else:
                data = json.loads(path.read_text())
                ok, notes = judge_results(data)
                notes.insert(0, f"read {path}")
                stale = _stale_note(Path.cwd(), data)
                if stale:
                    ok = False
                    notes.append(stale)
            verdict = "the eval suite passes" if ok else "the eval suite does NOT pass"
        passed &= ok
        print(f"{name}: {verdict}")
        for n in notes:
            print(f"  - {n}")
    if a.what in (None, "run"):
        print("m4: PASS" if passed else "m4: FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
