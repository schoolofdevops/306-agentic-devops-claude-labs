#!/usr/bin/env python3
"""Tokens per agent and model for the last Claude Code sessions started in this folder.

  python3 tools/usage.py [--last N] [--all] [--dir DIR]

Reads the session files Claude Code keeps for a folder: <config>/projects/<folder>/<session>.jsonl for the main
conversation and <session>/subagents/agent-*.jsonl (with agent-*.meta.json naming the profile) for each
subagent run. <config> is $CLAUDE_CONFIG_DIR or ~/.claude. Each API request is counted once. Input tokens
include cache writes and cache reads. Only interactive sessions are listed unless --all is given: headless runs (such
as team.sh audit) write session files here too. It prints tokens, not dollars: /cost in the session gives Claude Code's
own estimate in USD.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def project_dir(folder: Path) -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return config / "projects" / re.sub(r"[^A-Za-z0-9-]", "-", str(folder))


def count(jsonl: Path):
    """Return {model: [requests, input_tokens, output_tokens]} for one transcript, each request once."""
    seen, out = set(), {}
    for line in jsonl.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") != "assistant":
            continue
        msg = e.get("message") or {}
        u = msg.get("usage") or {}
        rid = e.get("requestId") or msg.get("id")
        model = msg.get("model")
        if not u or not model or model == "<synthetic>" or rid in seen:
            continue
        seen.add(rid)
        row = out.setdefault(model, [0, 0, 0])
        row[0] += 1
        row[1] += u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        row[2] += u.get("output_tokens", 0)
    return out


def interactive(jsonl: Path) -> bool:
    """True when the session was started from the terminal (entrypoint "cli"), not headless ("sdk-cli")."""
    for line in jsonl.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("entrypoint"):
            return e["entrypoint"] == "cli"
    return False


def session_rows(main: Path):
    rows = [("main", m, *v) for m, v in count(main).items()]
    sub = main.with_suffix("") / "subagents"
    if sub.is_dir():
        for f in sorted(sub.glob("agent-*.jsonl"), key=lambda p: p.stat().st_mtime):
            meta = f.with_suffix(".meta.json")
            name = "subagent"
            if meta.exists():
                try:
                    name = json.loads(meta.read_text()).get("agentType") or name
                except json.JSONDecodeError:
                    pass
            rows += [(name, m, *v) for m, v in count(f).items()]
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--last", type=int, default=2, help="how many sessions, newest last (default 2)")
    ap.add_argument("--all", action="store_true", help="include headless sessions (claude -p, team.sh audit)")
    ap.add_argument("--dir", default=".", help="the folder Claude was started in (default: here)")
    a = ap.parse_args(argv)
    pdir = project_dir(Path(a.dir).expanduser().resolve())
    if not pdir.is_dir():
        print(f"no Claude Code sessions recorded for this folder ({pdir.name})", file=sys.stderr)
        return 1
    sessions = sorted(pdir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    sessions = [s for s in sessions if session_rows(s) and (a.all or interactive(s))][-a.last:]
    for s in sessions:
        started = datetime.fromtimestamp(s.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(f"session {s.stem[:8]}  last write {started}")
        print(f"  {'agent':<14} {'model':<19} {'requests':>8} {'input tokens':>13} {'output tokens':>14}")
        tot = [0, 0, 0]
        for name, model, req, inp, outp in session_rows(s):
            print(f"  {name:<14} {model:<19} {req:>8} {inp:>13,} {outp:>14,}")
            tot = [tot[0] + req, tot[1] + inp, tot[2] + outp]
        print(f"  {'total':<14} {'':<19} {tot[0]:>8} {tot[1]:>13,} {tot[2]:>14,}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
