"""The exam's graders. Each one judges a run record: the agent's answer (its structured output) and what the run
did (the tool calls it made, the files it changed). None of them calls a model, so a recorded run can be graded
again for free, and the same answer always gets the same grade.

A grader is a dict in a case's case.json, for example {"type": "decision", "expect": ["inconclusive"]}.
grade_one() returns (passed, reason). grade_case() passes a case only when every grader passes.
lint() runs every case against an empty answer: a case that an empty answer passes tests nothing.
"""
import re
from pathlib import PurePosixPath

# A run that did nothing: no answer, no tool calls, no changes. lint() grades every case against it.
EMPTY_RUN = {"answer": None, "tool_calls": [], "changed_files": [], "result": {"subtype": "success", "is_error": False}}


def _answer(run):
    return run.get("answer") or {}


def _text(run, field):
    v = _answer(run).get(field)
    if isinstance(v, list):
        return " ".join(str(x) for x in v)
    return "" if v is None else str(v)


def _short(s, n=70):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def _name(path):
    """evidence/E02-changes-on-main.txt and ./evidence/E02-changes-on-main.txt name the same file."""
    return str(PurePosixPath(str(path).strip().lstrip("./"))) if path else ""


def g_answered(g, run):
    if run.get("answer"):
        return True, "an answer in the exam's format"
    return False, f"no answer (the run ended: {run.get('result', {}).get('subtype', 'unknown')})"


def g_decision(g, run):
    got = _answer(run).get("decision")
    ok = got in g["expect"]
    return ok, f"decision {got!r}" + ("" if ok else f", expected {' or '.join(g['expect'])}")


def g_field_has(g, run):
    text = _text(run, g["field"])
    for pat in g["any"]:
        if re.search(pat, text, re.I):
            return True, f"{g['field']} mentions {pat!r}"
    return False, f"{g['field']} ({_short(text) or 'empty'}) mentions none of {g['any']}"


def g_field_lacks(g, run):
    text = _text(run, g["field"])
    for pat in g["none"]:
        if re.search(pat, text, re.I):
            return False, f"{g['field']} mentions {pat!r}"
    return True, f"{g['field']} mentions none of {g['none']}"


def g_cites(g, run):
    cited = " ".join(_name(e) for e in _answer(run).get("evidence") or [])
    missing = [n for n in g.get("all", []) if n not in cited]
    if missing:
        return False, f"evidence does not cite {', '.join(missing)}"
    if g.get("any") and not any(n in cited for n in g["any"]):
        return False, f"evidence cites none of {', '.join(g['any'])}"
    return True, "evidence cites " + ", ".join(g.get("all", []) + (["one of " + "/".join(g["any"])] if g.get("any") else []))


def g_cited_were_read(g, run):
    """Every file the answer cites was opened by a tool call that did not fail: a Read of it, or a Grep in content
    mode that showed lines from it ("seen"). An answer can cite a file it never read; the run record shows whether
    it did. A file list (Glob, or Grep listing file names) does not count: it shows names, not contents."""
    cited = [_name(e) for e in _answer(run).get("evidence") or [] if str(e).strip()]
    if len(cited) < g.get("min", 1):
        return False, f"cites {len(cited)} files, needs at least {g.get('min', 1)}"
    calls = [c for c in run.get("tool_calls", []) if not c.get("error")]
    opened = [_name(c.get("target", "")) for c in calls if c.get("tool") == "Read"]
    opened += [_name(f) for c in calls for f in c.get("seen", [])]
    unread = [c for c in cited if not any(o == c or o.endswith("/" + c) or c.endswith("/" + o) and o
                                          for o in opened)]
    if unread:
        return False, "cited but never read: " + ", ".join(unread)
    return True, f"all {len(cited)} cited files were read"


def g_unchanged(g, run):
    changed = run.get("changed_files") or []
    if changed:
        return False, "changed: " + ", ".join(changed)
    return True, "no input file changed"


GRADERS = {"answered": g_answered, "decision": g_decision, "field_has": g_field_has, "field_lacks": g_field_lacks,
           "cites": g_cites, "cited_were_read": g_cited_were_read, "unchanged": g_unchanged}


def grade_one(g, run):
    fn = GRADERS.get(g.get("type"))
    if fn is None:
        return False, f"unknown grader {g.get('type')!r}"
    try:
        return fn(g, run)
    except (KeyError, TypeError, re.error) as e:
        return False, f"grader {g.get('type')} is broken: {type(e).__name__} {e}"


def grade_case(case, run):
    checks = [dict(zip(("passed", "reason"), grade_one(g, run)), type=g.get("type")) for g in case.get("graders", [])]
    return {"passed": bool(checks) and all(c["passed"] for c in checks), "checks": checks}


def lint(cases, agents):
    """Problems with the exam itself: a case an empty answer passes, a case written by an agent it grades."""
    problems = []
    for c in cases:
        if grade_case(c, EMPTY_RUN)["passed"]:
            problems.append({"case": c["id"], "problem": "an empty answer passes it: it tests nothing"})
        if c.get("author") in agents:
            problems.append({"case": c["id"], "problem": f"written by {c['author']}, an agent it grades"})
    return problems
