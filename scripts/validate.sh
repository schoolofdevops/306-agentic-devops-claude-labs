#!/usr/bin/env bash
# validate.sh: is this machine ready for "Agentic DevOps with Claude"?
#
#   1. checks every course tool is installed and new enough
#   2. starts Northstar (docker compose, profile core) and waits for it
#   3. checks orders-api, inventory-api and the database path answer
#   4. plants one fault, asks Claude (limited tools, capped spend) which service is unhealthy and why,
#      runs a keyword check on the answer, saves the faulty orders-api logs, then removes the fault and checks
#      Northstar is healthy again
#
# Usage: ./scripts/validate.sh [--skip-claude] [--budget USD]
# Ports: orders-api on 8080 and inventory-api on 8081, unless you export ORDERS_API_PORT / INVENTORY_API_PORT.
# Run it from the root of your clone. Northstar is left running; stop it with
#   docker compose --profile core down
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

SKIP_CLAUDE=0
BUDGET="1.00"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-claude) SKIP_CLAUDE=1 ;;
    --budget) BUDGET="$2"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

ORDERS_PORT="${ORDERS_API_PORT:-8080}"
INVENTORY_PORT="${INVENTORY_API_PORT:-8081}"
# docker compose, the checker and labs/m1/probe.sh all read these two variables.
export ORDERS_API_PORT="$ORDERS_PORT" INVENTORY_API_PORT="$INVENTORY_PORT"
FAULT_FILE="labs/m1/fault-db-password.compose.yaml"
COMPOSE=(docker compose --profile core)
step() { printf '\n==> %s\n' "$*"; }
# orders-api has no container health check, so "started" can come a few seconds before it answers.
wait_for_services() {
  for _ in $(seq 1 30); do
    python3 -m checkers.m1.check services >/dev/null 2>&1 && return 0
    sleep 2
  done
  return 0  # the next check prints the reason
}

step "1/4 Tools"
python3 -m checkers.m1.check tools

step "2/4 Start Northstar (first run builds two images; allow a few minutes)"
if ! up_out="$("${COMPOSE[@]}" up -d --build --wait --quiet-pull 2>&1)"; then
  printf '%s\n' "$up_out" | grep -vE '^\s*$' | tail -n 6
  echo
  echo "docker compose could not start Northstar (the lines above say why)."
  echo "If they say 'port is already allocated' or 'address already in use', another program holds a port:"
  echo "  export ORDERS_API_PORT=<free port> INVENTORY_API_PORT=<free port>, then run validate.sh again."
  echo "  Keep them exported in this terminal: the checker reads them too."
  exit 1
fi
printf '%s\n' "$up_out" | grep -vE '^\s*$' | tail -n 6

step "3/4 Services"
wait_for_services
python3 -m checkers.m1.check services

if [[ "$SKIP_CLAUDE" == 1 ]]; then
  step "4/4 Skipped (--skip-claude). Environment ready."
  exit 0
fi

step "4/4 One fault, one question"
TMP_BASE="${TMPDIR:-/tmp}"
RUN_DIR="$(mktemp -d "${TMP_BASE%/}/northstar-validate.XXXXXX")"
FAULT_LOG="$RUN_DIR/orders-api-fault.log"
# Restoring recreates the orders-api container, and its logs go with it. Save them first.
save_fault_logs() {
  [[ -s "$FAULT_LOG" ]] && return 0
  "${COMPOSE[@]}" logs --no-color orders-api > "$FAULT_LOG" 2>&1 || true
}
restore() {
  save_fault_logs
  "${COMPOSE[@]}" up -d --wait orders-api >/dev/null 2>&1 || true
  wait_for_services
}
trap restore EXIT

echo "Planting a fault: orders-api restarts with the wrong database password."
"${COMPOSE[@]}" -f docker-compose.yaml -f "$FAULT_FILE" up -d --wait orders-api >/dev/null 2>&1
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://localhost:${ORDERS_PORT}/healthz" && break
  sleep 2
done
code=$(curl -s -o /dev/null -w '%{http_code}' http://localhost:${ORDERS_PORT}/api/v1/orders || true)
echo "GET /api/v1/orders now returns HTTP $code"

if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
  echo "Note: ANTHROPIC_API_KEY is set, so this run bills that API key, not your subscription."
  echo "      To use your subscription: env -u ANTHROPIC_API_KEY ./scripts/validate.sh"
fi

QUESTION="Northstar runs locally with Docker Compose: orders-api, inventory-api and postgres. Users say they cannot list or place orders. Which service is unhealthy, and why? Investigate with docker compose ps, docker compose logs, and ./labs/m1/probe.sh <orders-api|inventory-api> <path>, which sends one GET request to that service (for example ./labs/m1/probe.sh orders-api /api/v1/orders). Change nothing. Answer in at most five lines: the service, the cause, and the one log line or response you relied on."
echo
echo "Asking Claude (only docker compose ps, docker compose logs and a GET-only probe; spend cap ${BUDGET} USD):"
echo "  $QUESTION"
OUT="$RUN_DIR/claude.json"
# The limits, and why each one is there:
#   --tools Bash               no Read, Edit, Write or web tools: only shell commands, and only these three:
#   --allowedTools ...         docker compose ps, docker compose logs, labs/m1/probe.sh (GET only, no curl)
#   --permission-mode dontAsk  anything not on that list is refused, not asked about
#   --setting-sources project  your personal allow rules (~/.claude/settings.json) do not widen the list
#   --strict-mcp-config        no MCP servers
#   --max-budget-usd           the run stops once its reported cost passes the cap
claude -p "$QUESTION" \
  --model sonnet \
  --output-format json \
  --max-budget-usd "$BUDGET" \
  --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
  --setting-sources project \
  --tools Bash \
  --permission-mode dontAsk \
  --allowedTools "Bash(docker compose ps:*)" "Bash(docker compose logs:*)" \
                 "Bash(./labs/m1/probe.sh:*)" "Bash(labs/m1/probe.sh:*)" \
  > "$OUT" || { echo "claude exited with an error; output in $OUT"; exit 1; }

echo
echo "Claude's answer:"
jq -r '.result' "$OUT" | sed 's/^/  | /'
jq -r '"cost: \(.total_cost_usd) USD (reported by Claude Code), turns: \(.num_turns), time: \(.duration_ms/1000|floor) s"' "$OUT"
jq -r 'if (.permission_denials // [] | length) > 0 then "refused tool calls: \(.permission_denials | length) (outside the limits above)" else empty end' "$OUT"
echo
jq -r '.result' "$OUT" | python3 -m checkers.m1.check answer --fault db-password || true
echo "  Wording differs per run. Passed or not, judge the answer against the evidence yourself."

save_fault_logs
if [[ -s "$FAULT_LOG" ]]; then
  echo "Faulty orders-api logs saved: $FAULT_LOG"
else
  echo "Could not save the faulty orders-api logs (see the setup page for how to plant the fault again)."
fi

echo
echo "Removing the fault: orders-api restarts with the right password."
trap - EXIT
restore
python3 -m checkers.m1.check services
echo
echo "Environment ready. Claude's raw run and the faulty logs are in $RUN_DIR"
