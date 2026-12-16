#!/usr/bin/env bash
# collect.sh - capture the evidence for one triage, read-only, into a folder.
#
#   collect.sh OUT_DIR
#
# It only reads: health and readiness probes, build info, /metrics twice
# WINDOW seconds apart, and the last 40 log lines of each service.
# It never restarts, scales or changes anything.
#
# Environment (defaults match docker-compose.yaml on the labs repo):
#   ORDERS_URL         http://localhost:${ORDERS_API_PORT:-8080}
#   INVENTORY_URL      http://localhost:${INVENTORY_API_PORT:-8081}
#   WINDOW             seconds between the two /metrics scrapes (default 30)
#   ORDERS_LOG_CMD     command that prints orders-api logs
#                      (default: docker compose logs --no-color --tail 40 orders-api)
#   INVENTORY_LOG_CMD  the same for inventory-api
set -uo pipefail

OUT="${1:?usage: collect.sh OUT_DIR}"
ORDERS_URL="${ORDERS_URL:-http://localhost:${ORDERS_API_PORT:-8080}}"
INVENTORY_URL="${INVENTORY_URL:-http://localhost:${INVENTORY_API_PORT:-8081}}"
WINDOW="${WINDOW:-30}"
ORDERS_LOG_CMD="${ORDERS_LOG_CMD:-docker compose logs --no-color --tail 40 orders-api}"
INVENTORY_LOG_CMD="${INVENTORY_LOG_CMD:-docker compose logs --no-color --tail 40 inventory-api}"

mkdir -p "$OUT"

probe() { # service path url
  local body code
  body="$(curl -s -m 5 -w '\n%{http_code}' "$3")" || true
  code="$(printf '%s' "$body" | tail -n1)"
  body="$(printf '%s' "$body" | sed '$d' | tr -d '\n')"
  printf '%-14s %-12s %s %s\n' "$1" "$2" "${code:-000}" "${body:--}"
}

{
  probe orders-api /healthz "$ORDERS_URL/healthz"
  probe orders-api /readyz "$ORDERS_URL/readyz"
  probe inventory-api /healthz "$INVENTORY_URL/healthz"
  probe inventory-api /readyz "$INVENTORY_URL/readyz"
} > "$OUT/probes.txt"

{
  probe orders-api /api/v1/info "$ORDERS_URL/api/v1/info"
  probe inventory-api /api/v1/info "$INVENTORY_URL/api/v1/info"
} > "$OUT/info.txt"

t0="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
curl -s -m 5 "$ORDERS_URL/metrics" > "$OUT/orders-api.t0.prom" || true
curl -s -m 5 "$INVENTORY_URL/metrics" > "$OUT/inventory-api.t0.prom" || true
sleep "$WINDOW"
t1="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
curl -s -m 5 "$ORDERS_URL/metrics" > "$OUT/orders-api.t1.prom" || true
curl -s -m 5 "$INVENTORY_URL/metrics" > "$OUT/inventory-api.t1.prom" || true
printf '{"t0": "%s", "t1": "%s", "seconds": %s}\n' "$t0" "$t1" "$WINDOW" > "$OUT/window.json"

sh -c "$ORDERS_LOG_CMD" > "$OUT/orders-api.log" 2>&1 || true
sh -c "$INVENTORY_LOG_CMD" > "$OUT/inventory-api.log" 2>&1 || true

echo "evidence in $OUT: $(ls "$OUT" | tr '\n' ' ')"
