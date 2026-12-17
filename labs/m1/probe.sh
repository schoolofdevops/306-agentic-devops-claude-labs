#!/usr/bin/env bash
# probe.sh: one read-only HTTP GET against a Northstar service on localhost.
#
#   labs/m1/probe.sh orders-api /api/v1/orders
#   labs/m1/probe.sh inventory-api /healthz
#
# scripts/validate.sh lets Claude run this instead of curl. curl can send POST, PUT and DELETE requests, upload
# files and reach any host; this script can only send a GET to orders-api or inventory-api on localhost, with a
# plain path (letters, digits and / _ . - ? = & %; no spaces, so no extra curl options). Anything else exits 2.
# Ports: 8080 and 8081, or ORDERS_API_PORT / INVENTORY_API_PORT.
set -euo pipefail

usage() { echo "usage: $0 orders-api|inventory-api /path   (one GET, plain path, nothing else)" >&2; exit 2; }

[[ $# -eq 2 ]] || usage
case "$1" in
  orders-api)    port="${ORDERS_API_PORT:-8080}" ;;
  inventory-api) port="${INVENTORY_API_PORT:-8081}" ;;
  *) usage ;;
esac
[[ "$2" =~ ^/[A-Za-z0-9/_.?=\&%-]*$ ]] || usage
[[ "$port" =~ ^[0-9]+$ ]] || usage

if ! curl -sS --max-time 5 --get -w '\nHTTP %{http_code}\n' "http://localhost:${port}$2" 2>/dev/null; then
  echo "no answer from $1 on localhost:${port}"
  exit 1
fi
