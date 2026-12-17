#!/usr/bin/env bash
# setup.sh - the throwaway database for Module 5, and the reset.
#
#   labs/m5/setup.sh            start the database m5-db (if it is not running) and load 1,240 throwaway orders
#   labs/m5/setup.sh --reset    the one-command reset: remove m5-db and start it again, data back as new, and
#                               labs/m5/controls/ back as on main (your edits to the controls are undone)
#   labs/m5/setup.sh --answer   skip forward: the reference controls for "Your call" from the solution/m5 branch
#   labs/m5/setup.sh status     how many orders the database holds, read as the owner
#   labs/m5/setup.sh --delete   remove m5-db and its credentials (the end of the module)
#
# m5-db is PostgreSQL 17 in one container, capped at 48 MB of memory, on 127.0.0.1:25432 only. It holds no real
# data. Two identities are created with fresh random passwords on every start, kept in labs/m5/.secrets/ (ignored
# by Git): the owner (what the application and its migrations use) and northstar_agent (read-only).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SECRETS="$HERE/.secrets"
NAME=m5-db
MIN_FREE_MB=80

ref() {  # prefer the remote branch, so your own commits never become the start state
  if git -C "$HERE" cat-file -e "origin/$1:labs/m5/controls" 2>/dev/null; then echo "origin/$1"
  elif git -C "$HERE" rev-parse -q --verify "$1" >/dev/null; then echo "$1"
  else echo "missing branch $1: run git fetch origin" >&2; exit 1; fi
}

owner_psql() { NORTHSTAR_DB_ENV="$SECRETS/owner.env" "$HERE/bin/psql" "$@"; }

free_mb() { docker run --rm alpine:3.21 free -m | awk '/^Mem:/ {print $7}'; }

start() {
  if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then echo "$NAME is already running"; status; return; fi
  docker ps -a --format '{{.Names}}' | grep -qx "$NAME" && docker rm -f "$NAME" >/dev/null
  local free; free="$(free_mb)"
  if [ "${free:-0}" -lt "$MIN_FREE_MB" ]; then
    echo "Docker has ${free} MB available; $NAME needs about $MIN_FREE_MB. Free some memory and run this again." >&2
    exit 1
  fi
  mkdir -p "$SECRETS"; chmod 700 "$SECRETS"
  local owner_pw agent_pw
  owner_pw="$(openssl rand -hex 12)"
  agent_pw="$(openssl rand -hex 12)"
  umask 077
  printf 'PGUSER=northstar_owner\nPGPASSWORD=%s\n' "$owner_pw" > "$SECRETS/owner.env"
  printf 'PGUSER=northstar_agent\nPGPASSWORD=%s\n' "$agent_pw" > "$SECRETS/agent.env"
  docker run -d --name "$NAME" --memory 48m --memory-swap 48m -p 127.0.0.1:25432:5432 \
    -e POSTGRES_USER=northstar_owner -e POSTGRES_PASSWORD="$owner_pw" -e POSTGRES_DB=northstar \
    -e POSTGRES_INITDB_ARGS="--auth-local=scram-sha-256 --auth-host=scram-sha-256" \
    postgres:17-alpine postgres -c shared_buffers=8MB -c max_connections=10 -c work_mem=1MB >/dev/null
  for _ in $(seq 1 30); do
    owner_psql -tAc 'select 1' >/dev/null 2>&1 && break
    sleep 1
  done
  owner_psql -q -v agent_password="$agent_pw" < "$HERE/seed.sql"
  echo "$NAME is up (PostgreSQL 17, 48 MB cap, 127.0.0.1:25432)"
  status
}

status() {
  owner_psql -tA -c "select coalesce(sum(n), 0) || ' orders' || coalesce(': ' || string_agg(status || ' ' || n, ', ' order by status), '') from (select status, count(*) n from orders group by status) s" 2>/dev/null \
    || echo "orders table: MISSING (run labs/m5/setup.sh --reset)"
}

case "${1:-}" in
  "") start ;;
  --reset)
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    (cd "$HERE/../.." && git checkout "$(ref main)" -- labs/m5/controls && git reset -q -- labs/m5/controls)
    echo "labs/m5/controls as on $(ref main)"
    start ;;
  --answer)
    SOL="$(ref solution/m5)"
    for f in rule.json sandbox.json; do git -C "$HERE" show "$SOL:labs/m5/answer/$f" > "$HERE/controls/$f"; done
    echo "labs/m5/controls/rule.json and sandbox.json from $SOL (the Your call answer)" ;;
  status) status ;;
  --delete) docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$SECRETS"; echo "$NAME removed" ;;
  *) echo "usage: $0 [--reset|--answer|status|--delete]" >&2; exit 2 ;;
esac
