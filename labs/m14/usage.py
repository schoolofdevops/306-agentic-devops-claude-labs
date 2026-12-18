#!/usr/bin/env python3
"""Tokens per agent and model for the last Claude Code sessions started in this folder.

  python3 tools/usage.py [--last N] [--all] [--dir DIR]
  python3 tools/usage.py --list                          sessions with their first prompt and subagents
  python3 tools/usage.py --session ID [--session ID ...] those sessions (an 8-character prefix is enough)
  python3 tools/usage.py --reads AGENT [--session ID]    what each run of that subagent was told and read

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


def entries(jsonl: Path):
    for line in jsonl.read_text(errors="replace").splitlines():
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def first_prompt(jsonl: Path) -> str:
    for e in entries(jsonl):
        if e.get("type") == "user":
            t = text_of((e.get("message") or {}).get("content")).strip()
            if t and not t.startswith("<"):
                return " ".join(t.split())
    return ""


def subagent_files(main: Path):
    sub = main.with_suffix("") / "subagents"
    if not sub.is_dir():
        return []
    out = []
    for f in sorted(sub.glob("agent-*.jsonl"), key=lambda p: p.stat().st_mtime):
        name = "subagent"
        meta = f.with_suffix(".meta.json")
        if meta.exists():
            try:
                name = json.loads(meta.read_text()).get("agentType") or name
            except json.JSONDecodeError:
                pass
        out.append((name, f))
    return out


def session_rows(main: Path):
    rows = [("main", m, *v) for m, v in count(main).items()]
    for name, f in subagent_files(main):
        rows += [(name, m, *v) for m, v in count(f).items()]
    return rows


def print_session(s: Path):
    started = datetime.fromtimestamp(s.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"session {s.stem[:8]}  last write {started}")
    print(f"  {'agent':<14} {'model':<19} {'requests':>8} {'input tokens':>13} {'output tokens':>14}")
    tot = [0, 0, 0]
    for name, model, req, inp, outp in session_rows(s):
        print(f"  {name:<14} {model:<19} {req:>8} {inp:>13,} {outp:>14,}")
        tot = [tot[0] + req, tot[1] + inp, tot[2] + outp]
    print(f"  {'total':<14} {'':<19} {tot[0]:>8} {tot[1]:>13,} {tot[2]:>14,}")
    print()


def print_reads(s: Path, agent: str, folder: Path) -> int:
    n = 0
    for name, f in subagent_files(s):
        if name != agent:
            continue
        n += 1
        prompt = ""
        lines, seen = [], set()
        for e in entries(f):
            msg = e.get("message") or {}
            if e.get("type") == "user" and not prompt:
                prompt = " ".join(text_of(msg.get("content")).split())
            for c in msg.get("content") or [] if isinstance(msg.get("content"), list) else []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") in ("Read", "Glob", "Grep", "Bash"):
                    if c.get("id") and c.get("id") in seen:
                        continue
                    seen.add(c.get("id"))
                    inp = c.get("input") or {}
                    arg = inp.get("file_path") or inp.get("pattern") or inp.get("command") or ""
                    arg = arg.replace(str(folder) + "/", "")
                    lines.append(f"  {c['name']} {arg}")
        print(f"{agent} run {n} (session {s.stem[:8]})")
        print(f"  prompt: {prompt[:400]}")
        print("\n".join(lines) if lines else "  (no tool calls)")
        print()
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--last", type=int, default=2, help="how many sessions, newest last (default 2)")
    ap.add_argument("--list", action="store_true", help="list sessions with their first prompt and subagents")
    ap.add_argument("--session", action="append", help="a session id or prefix; repeat for several")
    ap.add_argument("--reads", metavar="AGENT", help="what each run of this subagent was told and read")
    ap.add_argument("--all", action="store_true", help="include headless sessions (claude -p, team.sh audit)")
    ap.add_argument("--dir", default=".", help="the folder Claude was started in (default: here)")
    a = ap.parse_args(argv)
    folder = Path(a.dir).expanduser().resolve()
    pdir = project_dir(folder)
    if not pdir.is_dir():
        print(f"no Claude Code sessions recorded for this folder ({pdir.name})", file=sys.stderr)
        return 1
    allsess = sorted(pdir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    sessions = [s for s in allsess if session_rows(s) and (a.all or interactive(s))]
    if a.session:
        chosen = []
        for sid in a.session:
            hit = [s for s in allsess if s.stem.startswith(sid.lower())]
            if not hit:
                print(f"no session starting with {sid} in this folder (team.sh usage --list shows them)", file=sys.stderr)
                return 1
            chosen.append(hit[-1])
        sessions = chosen
    if a.list:
        for s in sessions[-max(a.last, 6):]:
            agents = [n for n, _ in subagent_files(s)]
            summary = ", ".join(f"{n} x{agents.count(n)}" for n in dict.fromkeys(agents)) or "no subagents"
            started = datetime.fromtimestamp(s.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            print(f"session {s.stem[:8]}  last write {started}  {summary}")
            print(f"  first prompt: {first_prompt(s)[:90]}")
        return 0
    if a.reads:
        pool = sessions if a.session else sessions[-1:]
        found = sum(print_reads(s, a.reads, folder) for s in pool)
        if not found:
            print(f"no run of {a.reads} in that session", file=sys.stderr)
            return 1
        return 0
    for s in sessions if a.session else sessions[-a.last:]:
        print_session(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
