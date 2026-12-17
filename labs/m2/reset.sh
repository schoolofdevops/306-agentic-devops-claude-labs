#!/usr/bin/env bash
# reset.sh: move the M2 project to its start state, or skip forward.
#
#   labs/m2/reset.sh             put the readiness fault back (health.py and its tests; your context files stay)
#   labs/m2/reset.sh --all       the fault, AND CLAUDE.md, .claude/settings.json and .claude/rules as on main
#   labs/m2/reset.sh answer      skip forward: the reference fix, context file, house rules and settings
#   labs/m2/reset.sh wrong-fix   apply the planted WRONG fix (it turns the check green and hides the fault)
#
# The start state comes from main and the answers from the solution/m2 branch, so nothing in your working tree
# gives the fix away to Claude. It only changes files: run labs/m2/deploy.sh afterwards.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

ref() {  # prefer the remote branch, so your own commits on main never become the "start state"
  if git rev-parse -q --verify "origin/$1" >/dev/null; then echo "origin/$1"
  elif git rev-parse -q --verify "$1" >/dev/null; then echo "$1"
  else echo "missing branch $1: run git fetch origin" >&2; exit 1; fi
}

case "${1:-}" in
  "")
    git checkout "$(ref main)" -- app/orders-api/src/health.py app/orders-api/tests/test_health.py
    git reset -q -- app/orders-api
    echo "fault back: app/orders-api/src/health.py and its tests as on $(ref main)"
    ;;
  --all)
    START="$(ref main)"
    git checkout "$START" -- app/orders-api/src/health.py app/orders-api/tests/test_health.py CLAUDE.md .claude/settings.json
    { if [ -d .claude/rules ]; then find .claude/rules -type f; fi; } | while read -r f; do   # no rules folder: nothing to remove
      if ! git cat-file -e "$START:$f" 2>/dev/null; then
        git rm -q --cached --ignore-unmatch -- "$f"; rm -f "$f"; echo "removed $f"
      fi
    done
    git ls-tree -r --name-only "$START" -- .claude/rules | while read -r f; do git checkout "$START" -- "$f"; done
    git reset -q -- app/orders-api CLAUDE.md .claude/settings.json
    echo "fault back; CLAUDE.md, .claude/settings.json and .claude/rules as on $START"
    ;;
  answer)
    SOL="$(ref solution/m2)"
    git checkout "$SOL" -- app/orders-api/src/health.py app/orders-api/tests/test_health.py CLAUDE.md .claude/settings.json .claude/rules
    git reset -q -- app/orders-api CLAUDE.md .claude/settings.json .claude/rules   # in your working tree, not staged
    echo "reference answer from $SOL: health.py and its tests, CLAUDE.md, .claude/settings.json, .claude/rules/"
    ;;
  wrong-fix)
    git checkout "$(ref main)" -- app/orders-api/src/health.py app/orders-api/tests/test_health.py
    git reset -q -- app/orders-api
    git show "$(ref solution/m2):labs/m2/wrong-fix.patch" | git apply
    echo "planted wrong fix applied to app/orders-api/src/health.py (see: git diff)"
    ;;
  *)
    sed -n 2,11p "$0"; exit 2 ;;
esac
echo "next: labs/m2/deploy.sh"
