#!/usr/bin/env bash
# deploy.sh: deploy orders-api the way Northstar does it locally, and refuse to call it done until it is ready.
#
#   labs/m2/deploy.sh
#
# Rebuilds the orders-api image from your working tree, restarts the container (Postgres and inventory-api start
# too if they are not running), then waits for GET /readyz to say "ready". Exit 0 = deployed and ready,
# 1 = the deploy failed (the last /readyz answer is printed). Honours ORDERS_API_PORT (default 8080).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 1

PORT="${ORDERS_API_PORT:-8080}"
WAIT="${DEPLOY_WAIT:-30}"
LOG="${TMPDIR:-/tmp}"; LOG="${LOG%/}/northstar-deploy.log"

echo "==> build and start orders-api (build log: $LOG)"
if ! docker compose --profile core up -d --build orders-api >"$LOG" 2>&1; then
  tail -n 20 "$LOG"
  echo "deploy FAILED: docker compose could not build or start orders-api"
  exit 1
fi

echo "==> wait up to ${WAIT}s for GET /readyz to say ready"
body=""
for _ in $(seq 1 "$WAIT"); do
  body="$(curl -s --max-time 3 "http://localhost:${PORT}/readyz" || true)"
  if [ "$(printf '%s' "$body" | jq -r '.status? // empty' 2>/dev/null)" = "ready" ]; then
    echo "  /readyz: $body"
    echo "deploy OK: orders-api is ready"
    exit 0
  fi
  sleep 1
done
echo "  /readyz: ${body:-no answer}"
echo "deploy FAILED: orders-api did not become ready in ${WAIT}s"
exit 1
