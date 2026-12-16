#!/usr/bin/env bash
# run.sh: run the same job once all on the top model, or routed to cheaper subagents; then compare the two.
#
#   labs/m2/routing/run.sh all-opus     main session Opus, subagents scout and fixer ALSO on Opus
#   labs/m2/routing/run.sh routed       main session Opus, scout on Haiku, fixer on Sonnet (agents.json)
#   labs/m2/routing/run.sh report       both runs side by side: cost, cost by model, time, subagents used
#
# Both runs use the same prompt (job.txt), the same two subagents and the same tools; only the subagents' model
# differs. Start each from the same state: labs/m2/reset.sh (the fault back) with your house rules in place.
# Spend cap per run: MAX_BUDGET_USD (default 2.00). Uses your subscription: ANTHROPIC_API_KEY is removed for the run.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
HERE=labs/m2/routing
OUTDIR="${TMPDIR:-/tmp}"; OUTDIR="${OUTDIR%/}"

summary() {  # $1 = run name; prints one block from the saved result
  local f="$OUTDIR/m2-routing-$1.json"
  [ -f "$f" ] || { echo "run: $1   (not run yet)"; return; }
  jq -r --arg run "$1" --arg wall "$(cat "$OUTDIR/m2-routing-$1.wall" 2>/dev/null || echo '?')" '
    "run: \($run)   cost: \(.total_cost_usd * 1000 | round / 1000) USD   time: \($wall) s",
    (.modelUsage | to_entries[] | "  \(.key): \(.value.costUSD * 1000 | round / 1000) USD"),
    "  subagents used: \(.subagent_stats.by_type // {} | to_entries | map("\(.key) x\(.value)") | join(", "))"' "$f"
}

case "${1:-}" in
  all-opus) AGENTS="$(jq -c 'map_values(.model = "opus")' "$HERE/agents.json")" ;;
  routed)   AGENTS="$(jq -c . "$HERE/agents.json")" ;;
  report)   summary all-opus; echo; summary routed; exit 0 ;;
  *) sed -n 2,11p "$0"; exit 2 ;;
esac
start=$(date +%s)
env -u ANTHROPIC_API_KEY claude -p "$(cat "$HERE/job.txt")" \
  --model opus --agents "$AGENTS" --permission-mode auto \
  --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
  --max-budget-usd "${MAX_BUDGET_USD:-2.00}" --output-format json > "$OUTDIR/m2-routing-$1.json"
echo $(( $(date +%s) - start )) > "$OUTDIR/m2-routing-$1.wall"
jq -r .result "$OUTDIR/m2-routing-$1.json"
echo; summary "$1"
