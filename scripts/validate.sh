#!/usr/bin/env bash
# validate.sh: is this machine ready for "Agentic DevOps with Claude"?
#
#   1. checks every course tool is installed and new enough
#   2. starts Northstar (docker compose, profile core) and waits for it
#   3. checks orders-api, inventory-api and the database path answer
#   4. plants one fault, asks Claude (read-only, capped spend) which service is unhealthy and why,
#      grades the answer, then removes the fault and checks Northstar is healthy again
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
"${COMPOSE[@]}" up -d --build --wait --quiet-pull 2>&1 | grep -vE '^\s*$' | tail -n 6

step "3/4 Services"
wait_for_services
python3 -m checkers.m1.check services

if [[ "$SKIP_CLAUDE" == 1 ]]; then
  step "4/4 Skipped (--skip-claude). Environment ready."
  exit 0
fi

step "4/4 One fault, one question"
restore() {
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

QUESTION="Northstar runs locally with Docker Compose: orders-api (localhost:${ORDERS_PORT}), inventory-api (localhost:${INVENTORY_PORT}) and postgres. Users say they cannot list or place orders. Which service is unhealthy, and why? Investigate read-only with docker compose ps, docker compose logs and curl against localhost. Change nothing. Answer in at most five lines: the service, the cause, and the one log line or response you relied on."
echo
echo "Asking Claude (read-only tools, spend cap ${BUDGET} USD):"
echo "  $QUESTION"
TMP_DIR="${TMPDIR:-/tmp}"
OUT="$(mktemp "${TMP_DIR%/}/northstar-validate.XXXXXX")"
claude -p "$QUESTION" \
  --model sonnet \
  --output-format json \
  --max-budget-usd "$BUDGET" \
  --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
  --allowedTools "Bash(docker compose ps:*)" "Bash(docker compose logs:*)" "Bash(curl:*)" "Read" \
  --disallowedTools "Edit" "Write" "NotebookEdit" \
  > "$OUT" || { echo "claude exited with an error; output in $OUT"; exit 1; }

echo
echo "Claude's answer:"
jq -r '.result' "$OUT" | sed 's/^/  | /'
jq -r '"cost: \(.total_cost_usd) USD, turns: \(.num_turns), time: \(.duration_ms/1000|floor) s"' "$OUT"
echo
jq -r '.result' "$OUT" | python3 -m checkers.m1.check answer --fault db-password || \
  echo "  (wording differs per run; read the answer against the evidence before you trust it)"

echo
echo "Removing the fault: orders-api restarts with the right password."
trap - EXIT
restore
python3 -m checkers.m1.check services
echo
echo "Environment ready. Raw run saved in $OUT"
