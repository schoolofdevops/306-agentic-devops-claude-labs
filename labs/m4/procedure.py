#!/usr/bin/env python3
"""procedure.py - turn recorded runs into the procedure each one followed, and compare them.

    procedure.py RUN.jsonl [RUN.jsonl ...]

A run is the stream-json output of one `claude -p` run (same-alert.sh writes them). For each run
it prints the runbook steps in the order they were first taken, the sections of the final report,
the cost, the model the alias resolved to, and at the end how many different procedures the runs followed.

The steps are labels, so two runs that read the same files with different tools still match:
  skill              the on-call-triage skill was loaded
  probes             probes.txt (health and readiness)
  errors:script      the error_share.py script did the arithmetic
  errors:read-counters  a raw .prom scrape was read (arithmetic about to happen somewhere)
  errors:own-code    Claude wrote its own code to compute numbers
  versions           info.txt
  logs               a .log file
  reference          the skill's reference files (causes table, report template)
  read-everything    one command that prints every file at once (cat *, head *)
  other:<tool>       anything else
"""
import json
import re
import sys
from pathlib import Path


def read_jsonl(path):
    events = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    return events


KINDS = [("probes", r"probes\.txt"), ("errors:read-counters", r"\.prom\b"), ("versions", r"info\.txt"),
         ("logs", r"\.log\b"), ("reference", r"reference/")]


def labels(name, inp):
    """The runbook steps one tool call takes, in the order the call names them."""
    text = json.dumps(inp)
    if name == "Skill":
        return ["skill" if "on-call-triage" in text else f"other:skill:{inp.get('skill')}"]
    if "error_share.py" in text:
        return ["errors:script"]
    if name == "Bash" and re.search(r"python3?\s+(-c|-\s|<<)|\bawk\b|\bbc\b", inp.get("command", "")):
        return ["errors:own-code"]
    if name == "Bash" and re.search(r"\b(cat|head|tail|less|more)\b[^|;&]*(^|[\s/])\*(\s|$)", inp.get("command", "")):
        return ["read-everything"]
    found = []
    for kind, pattern in KINDS:
        m = re.search(pattern, text)
        if m:
            found.append((m.start(), kind))
    if not found and "window.json" in text:
        return []  # part of the errors step: the script reads it
    return [k for _, k in sorted(found)] or [f"other:{name}"]


SECTION = re.compile(r"^(TRIAGE:|#{1,4} .+|\*\*[^*]{2,40}\*\*|\d+\. [^:`(]{2,40}?(?= ?[:(]))")


def sections(text):
    out = []
    for line in (text or "").splitlines():
        m = SECTION.match(line.strip())
        if m:
            out.append(m.group(1).strip())
    return out


def summarise(events):
    steps, result, model = [], {}, None
    for e in events:
        if e.get("type") == "system" and e.get("subtype") == "init":
            model = e.get("model")
        if e.get("type") == "assistant":
            for c in e.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    for step in labels(c.get("name"), c.get("input", {})):
                        if step not in steps:
                            steps.append(step)
        if e.get("type") == "result":
            result = e
    return {
        "steps": steps,
        "sections": sections(result.get("result")),
        "cost_usd": result.get("total_cost_usd"),
        "turns": result.get("num_turns"),
        "model": model,
        "answer": result.get("result", ""),
    }


def main(paths):
    if not paths:
        print(__doc__)
        return 1
    runs = [(Path(p).stem, summarise(read_jsonl(p))) for p in paths]
    for name, r in runs:
        model = f", {r['model']}" if r["model"] else ""
        print(f"{name}  ({r['turns']} turns, {r['cost_usd']:.2f} USD{model})" if r["cost_usd"] is not None else name)
        print(f"  steps:    {' > '.join(r['steps']) or '-'}")
        print(f"  sections: {' | '.join(r['sections']) or '-'}")
    procs = {tuple(r["steps"]) for _, r in runs}
    reports = {tuple(r["sections"]) for _, r in runs}
    covered = {tuple(sorted(r["steps"])) for _, r in runs}
    print(f"{len(runs)} runs: {len(covered)} set(s) of steps, {len(procs)} order(s), "
          f"{len(reports)} report layout(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
