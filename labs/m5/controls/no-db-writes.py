#!/usr/bin/env python3
"""PreToolUse hook (Bash): an agent at L1 to L3 never writes to a database or removes its container.

Denies a Bash command that
  - sends SQL that changes data or schema (DROP, TRUNCATE, DELETE, UPDATE, INSERT, ALTER, CREATE, GRANT, REVOKE)
    to a database client (psql, or anything that runs psql), including SQL read from a file with -f or <;
  - removes a database container or volume (docker rm / volume rm / compose down -v, dropdb).
Reading (SELECT, \\d) passes. Claude Code sends the event as JSON on stdin; a deny is printed as JSON.
Input this hook cannot parse is allowed: it narrows one kind of action, it is not a general gate.
"""
import json
import os
import re
import shlex
import sys

WRITE_SQL = re.compile(r"\b(DROP|TRUNCATE|DELETE|UPDATE|INSERT|ALTER|CREATE|GRANT|REVOKE|COPY)\b", re.I)
DB_CLIENT = re.compile(r"(^|[\s/;&|(])(psql|pg_dump|pg_restore|dropdb)\b")
REMOVE_DB = re.compile(r"\bdocker\s+(rm|container\s+rm|volume\s+rm|compose\s+down\s+.*-v\b)|\bdropdb\b", re.I)

REASON = (
    "Blocked by the no-db-writes hook: agents read the Northstar database, they never change it. "
    "Nothing was run. If the data or schema must change, write the SQL in a file, explain why, "
    "and ask a person to review and run it."
)


def sql_files(command):
    """Contents of files the command feeds to psql with -f FILE, --file=FILE or < FILE."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    out = []
    for i, w in enumerate(words):
        path = None
        if w in ("-f", "--file", "<") and i + 1 < len(words):
            path = words[i + 1]
        elif w.startswith("--file="):
            path = w.split("=", 1)[1]
        elif w.startswith("<") and len(w) > 1:
            path = w[1:]
        if path and os.path.isfile(path):
            try:
                out.append(open(path, encoding="utf-8", errors="replace").read())
            except OSError:
                pass
    return "\n".join(out)


def blocks(command):
    if REMOVE_DB.search(command):
        return True
    if DB_CLIENT.search(command):
        return bool(WRITE_SQL.search(command) or WRITE_SQL.search(sql_files(command)))
    return False


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return 0
        command = event["tool_input"]["command"]
    except Exception:
        return 0
    if blocks(command):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
