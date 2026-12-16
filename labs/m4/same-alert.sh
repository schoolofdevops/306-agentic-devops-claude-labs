#!/usr/bin/env bash
# same-alert.sh - give Claude the same alert several times and record the procedure of each run.
#
#   labs/m4/same-alert.sh [--with-skill] [--runs N] [--fault NAME] [--model MODEL]
#
# Each run starts in a fresh temporary folder that holds only the evidence captured at alert
# time (skills/evals/fault-NAME/evidence), so runs cannot see each other or this repository.
# --with-skill loads the skills pack (skills/) as a plugin; without it no plugin is loaded.
# Only your project settings load (--setting-sources project): your personal skills, hooks and
# CLAUDE.md stay out of the comparison. Spend cap: 0.50 USD per run.
#
# Output: labs/m4/runs/<with|without>-<time>/run-N.jsonl, then the procedure of every run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WITH=0; RUNS=2; FAULT=config-drift; MODEL=sonnet
while [ $# -gt 0 ]; do
  case "$1" in
    --with-skill) WITH=1 ;;
    --runs) RUNS="$2"; shift ;;
    --fault) FAULT="$2"; shift ;;
    --model) MODEL="$2"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
EVIDENCE="$ROOT/skills/evals/fault-$FAULT/evidence"
[ -d "$EVIDENCE" ] || { echo "no evidence for fault '$FAULT' at $EVIDENCE" >&2; exit 2; }

ARM=without; PLUGIN=()
if [ "$WITH" = 1 ]; then ARM=with; PLUGIN=(--plugin-dir "$ROOT/skills"); fi
OUT="$ROOT/labs/m4/runs/$ARM-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
PROMPT='ALERT OrdersApiHighErrorRate is firing for orders-api on the Northstar shop: 5xx above 5% for 2 minutes. The evidence was captured at alert time into ./evidence/ (the live services are not reachable from here). Triage it and tell me the cause.'

for i in $(seq 1 "$RUNS"); do
  WS="$(mktemp -d)"; cp -R "$EVIDENCE" "$WS/evidence"
  echo "run $i/$RUNS ($ARM the skill, $MODEL) in $WS" >&2
  ( cd "$WS" && claude -p "$PROMPT" --model "$MODEL" --max-budget-usd 0.50 \
      --strict-mcp-config --mcp-config '{"mcpServers":{}}' --setting-sources project \
      ${PLUGIN[@]+"${PLUGIN[@]}"} --output-format stream-json --verbose \
      --allowedTools Read Glob Grep Skill "Bash(python3 *)" "Bash(cat *)" "Bash(ls *)" \
                     "Bash(grep *)" "Bash(head *)" "Bash(tail *)" "Bash(wc *)" "Bash(bash *)" \
  ) > "$OUT/run-$i.jsonl" || echo "run $i ended with an error (see $OUT/run-$i.jsonl)" >&2
  rm -rf "$WS"
done
python3 "$ROOT/labs/m4/procedure.py" "$OUT"/run-*.jsonl
