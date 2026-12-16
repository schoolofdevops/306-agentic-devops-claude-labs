#!/usr/bin/env python3
"""PreToolUse hook (Bash): Claude may read labs/m2/deploy.sh, but may not run it.

At authority level L2 the agent proposes and edits; a person deploys. This hook denies a Bash command that RUNS
deploy.sh (labs/m2/deploy.sh, ./labs/m2/deploy.sh, bash labs/m2/deploy.sh, ...). Commands that only read or mention
it (cat, grep, git log, echo) pass. Claude Code sends the event as JSON on stdin; a deny is printed as JSON.
Any input this hook cannot parse is allowed: it narrows one action, it is not a general gate.
"""
import json
import os
import re
import shlex
import sys

REASON = (
    "labs/m2/deploy.sh was not run: at this authority level deploys are made by a person. "
    "Claude proposes and edits; ask the person to run labs/m2/deploy.sh and report what it prints."
)
SHELLS = {"bash", "sh", "zsh", "source", "."}
WRAPPERS = {"env", "sudo", "nohup", "time", "exec", "command", "nice"}


def target_of(words):
    """The thing this simple command executes (a script path), or None."""
    words = list(words)
    while words and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or words[0] in WRAPPERS):
        words.pop(0)
    if not words:
        return None
    head = os.path.basename(words[0])
    if head in SHELLS:
        rest = words[1:]
        if "-c" in rest[:2] and len(rest) > rest.index("-c") + 1:
            return ("inline", rest[rest.index("-c") + 1])
        if "-n" in rest:  # bash -n only checks the syntax
            return None
        rest = [w for w in rest if not w.startswith("-")]
        return ("file", rest[0]) if rest else None
    return ("file", words[0])


def runs_deploy(command, depth=0):
    for part in re.split(r"&&|\|\||[;&|\n]", command):
        try:
            words = shlex.split(part, comments=False)
        except ValueError:
            words = part.split()
        t = target_of(words)
        if not t:
            continue
        kind, value = t
        if kind == "inline" and depth < 3 and runs_deploy(value, depth + 1):
            return True
        if kind == "file" and os.path.basename(value) == "deploy.sh":
            return True
    return False


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return 0
        command = event["tool_input"]["command"]
    except Exception:
        return 0
    if runs_deploy(command):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
