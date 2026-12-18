#!/usr/bin/env bash
# exam.sh - Module 17: the promotion exam for Northstar's agents.
#
#   labs/m17/exam.sh init [DIR]    make the exam workspace DIR (default ~/m17): exam.py and its graders, the ten
#                                  cases in cases/, the agents in agents/ (Module 14's investigator, Module 16's
#                                  responder, and the planted quick-closer), their contracts, the recorded runs in
#                                  runs/recorded/, and the telemetry stack in telemetry/. Changes nothing else.
#
# Everything after init happens in DIR with python3 exam.py (see its --help). No model is called until you ask for
# a live run.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LABS="$(cd "$HERE/../.." && pwd)"
die() { echo "exam.sh: $*" >&2; exit 1; }

init() {
  local dir="${1:-$HOME/m17}"
  [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ] && die "$dir exists and is not empty"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "exam.py needs Python 3.11 or later (tomllib)"
  mkdir -p "$dir/runs/recorded" "$dir/runs/live" "$dir/scorecards"
  cp -R "$HERE/workspace/." "$dir/"
  rm -rf "$dir/__pycache__"
  cp "$LABS"/fixtures/m17/agents/*.md "$dir/agents/"
  cp -R "$LABS"/fixtures/m17/recorded/. "$dir/runs/recorded/"
  mkdir -p "$dir/runs/drills" && cp "$LABS"/fixtures/m17/drills/*.json "$dir/runs/drills/"
  echo "workspace ready: ${dir/#$HOME/\~}"
  echo "  agents:    $(cd "$dir/agents" && ls *.md | sed 's/\.md$//' | tr '\n' ' ')"
  echo "  cases:     $(ls "$dir/cases" | wc -l | tr -d ' ') in cases/ ($(cd "$dir/cases" && ls | head -1) ... $(cd "$dir/cases" && ls | tail -1))"
  echo "  contracts: $(cd "$dir/contracts" && ls *.toml 2>/dev/null | tr '\n' ' ')"
  echo "  recorded:  $(find "$dir/runs/recorded" -name '*.json' | wc -l | tr -d ' ') runs in runs/recorded/"
}

case "${1:-}" in
  init) shift; init "$@" ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
