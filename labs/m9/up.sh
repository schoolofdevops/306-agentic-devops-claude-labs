#!/usr/bin/env bash
# Start the application with Prometheus, Alertmanager and Grafana, and give Claude's Grafana token its scratch folder.
#   labs/m9/up.sh ~/northstar           # start (or update) the stack
#   labs/m9/up.sh ~/northstar --down    # stop it and delete its data (database, metrics, Grafana)
# Needs compose.yaml and compose.observability.yaml in the repository (Step 1 makes the second one).
# Ports: ORDERS_API_PORT, INVENTORY_API_PORT, PROMETHEUS_PORT, ALERTMANAGER_PORT, GRAFANA_PORT (defaults 8080, 8081,
# 9090, 9093, 3000), all on 127.0.0.1.
set -euo pipefail
REPO="$(cd "${1:?usage: up.sh <your northstar repository> [--down]}" && pwd)"
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO"
[[ -f compose.yaml && -f compose.observability.yaml ]] || { echo "need compose.yaml and compose.observability.yaml in $REPO" >&2; exit 1; }
DC=(docker compose -f compose.yaml -f compose.observability.yaml)
if [[ "${2:-}" == "--down" ]]; then
  "${DC[@]}" down -v --remove-orphans && echo "stack stopped, its volumes deleted"
  exit 0
fi
mkdir -p .secrets && chmod 700 .secrets
if ! grep -qxF ".secrets/" .gitignore 2>/dev/null; then
  echo ".secrets/" >> .gitignore && echo "added .secrets/ to .gitignore"
fi
if [[ ! -s .secrets/grafana-admin.password ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(18))' > .secrets/grafana-admin.password
  chmod 644 .secrets/grafana-admin.password   # Grafana's container user must read it; the folder is 700
  echo "Grafana admin password written to .secrets/grafana-admin.password"
fi
"${DC[@]}" up -d --build --wait
# Prometheus reads rule files at start and on SIGHUP: reload so new or regenerated rules are loaded.
"${DC[@]}" kill -s SIGHUP prometheus >/dev/null && echo "Prometheus reloaded its configuration and rules"
"${DC[@]}" ps --format '{{.Service}}	{{.Status}}'
python3 "$HERE/grafana_scratch.py" --repo "$REPO" --grafana "http://127.0.0.1:${GRAFANA_PORT:-3000}"
cat <<URLS
orders-api     http://127.0.0.1:${ORDERS_API_PORT:-8080}
inventory-api  http://127.0.0.1:${INVENTORY_API_PORT:-8081}
Prometheus     http://127.0.0.1:${PROMETHEUS_PORT:-9090}
Alertmanager   http://127.0.0.1:${ALERTMANAGER_PORT:-9093}
Grafana        http://127.0.0.1:${GRAFANA_PORT:-3000}  (user admin, password in .secrets/grafana-admin.password)
URLS
