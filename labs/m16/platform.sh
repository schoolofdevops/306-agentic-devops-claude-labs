#!/usr/bin/env bash
# platform.sh - Module 16's platform side: the workspace, the small Northstar stack the alert comes from, a Git remote
# that stands in for GitHub (pull requests, branch protection), and the person's review and merge.
#
#   labs/m16/platform.sh init [DIR]     make the workspace (default ~/m16): the remote, your checkout of the platform
#                                       repository, the starter responder and the alert payloads. Changes nothing else
#   labs/m16/platform.sh up             build inventory-api (once) and start the stack: inventory-api with steady
#                                       traffic, Prometheus with one alert rule, Alertmanager posting to the responder
#   labs/m16/platform.sh down           stop the stack and delete its data
#   labs/m16/platform.sh break          a teammate's reviewed change turns fault injection on; it is merged and deployed
#   labs/m16/platform.sh storm [N] [S]  send N copies (default 20) of one alert to the responder, S seconds apart
#                                       (default 3): one incident, many notifications. Each storm is a new incident
#   labs/m16/platform.sh alert [FILE]   send one new alert (default alerts/storm.json; a new fingerprint each time,
#                                       so each is its own incident)
#   labs/m16/platform.sh send FILE      send an alert payload (a JSON file) to the responder exactly as it is
#   labs/m16/platform.sh prs            list the pull requests on the remote
#   labs/m16/platform.sh review PR-n    show what a pull request changes and why; records the commit you reviewed
#   labs/m16/platform.sh merge PR-n     merge the reviewed commit into main with a Reviewed-by: line, push, deploy
#   labs/m16/platform.sh close PR-n|--all   close pull requests without merging (deletes their branches)
#   labs/m16/platform.sh status         firing alerts, inventory-api's fault settings, open pull requests, kill switch
#
# The workspace is $M16_HOME (default ~/m16). Ports: INVENTORY_API_PORT, PROMETHEUS_PORT, ALERTMANAGER_PORT and
# RESPONDER_PORT (defaults 8081, 9090, 9093, 8090).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
H="${M16_HOME:-$HOME/m16}"
P="$H/platform"
IMAGE=northstar/inventory-api:m16
R_PORT="${RESPONDER_PORT:-8090}"
PROM="http://127.0.0.1:${PROMETHEUS_PORT:-9090}"
INV="http://127.0.0.1:${INVENTORY_API_PORT:-8081}"

need_home() { [ -d "$P/.git" ] || { echo "no workspace at $H: run labs/m16/platform.sh init first" >&2; exit 2; }; }
dc() { (cd "$P" && M16_AM_CONFIG="$H/.m16/alertmanager.yml" docker compose "$@"); }
pr_file() { local f="$H/pulls/$1.json"; [ -f "$f" ] || { echo "no pull request $1 (see: platform.sh prs)" >&2; exit 2; }; echo "$f"; }
pr_field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]] or "")' "$1" "$2"; }
pr_set() { python3 - "$@" <<'PY'
import json, sys
path, *kv = sys.argv[1:]
d = json.load(open(path))
for pair in kv:
    k, v = pair.split("=", 1)
    d[k] = v
json.dump(d, open(path, "w"), indent=2)
PY
}
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

init() {
  local dir="${1:-$H}"
  [ -e "$dir" ] && { echo "$dir exists: choose another folder or remove it first" >&2; exit 2; }
  mkdir -p "$dir"/{chat,pulls,.m16,alerts}
  dir="$(cd "$dir" && pwd)"
  local tmp; tmp="$(mktemp -d)"
  cp -R "$HERE/workspace/platform/." "$tmp/"
  find "$tmp" -name __pycache__ -prune -exec rm -rf {} +
  git -C "$tmp" init -q -b main
  git -C "$tmp" add .
  git -C "$tmp" -c user.name=Kabir -c user.email=kabir@northstar.invalid commit -q -m "Northstar platform: inventory-api settings, alert rule, runbooks"
  git clone -q --bare "$tmp" "$dir/remote.git"
  rm -rf "$tmp"
  cp "$HERE/hooks/pre-receive" "$HERE/hooks/post-receive" "$dir/remote.git/hooks/"
  git clone -q "$dir/remote.git" "$dir/platform"
  git -C "$dir/platform" config user.name "Ana (on call)"
  git -C "$dir/platform" config user.email ana@northstar.invalid
  cp -R "$HERE/workspace/responder" "$dir/responder"
  rm -rf "$dir/responder/.venv" "$dir/responder/state" "$dir/responder/work"
  find "$dir/responder" -name __pycache__ -prune -exec rm -rf {} +
  cp "$ROOT"/fixtures/m16/*.json "$dir/alerts/"
  : > "$dir/chat/ops.log"
  echo "workspace ready: $dir"
  (cd "$dir" && find remote.git/hooks/pre-receive remote.git/hooks/post-receive platform responder alerts chat -type f \
     -not -path '*/.git/*' | sort | sed 's/^/  /')
}

up() {
  need_home
  docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "building $IMAGE from app/inventory-api (once)"; docker build -q -t "$IMAGE" "$ROOT/app/inventory-api" >/dev/null; }
  sed "s|host.docker.internal:8090|host.docker.internal:$R_PORT|" "$P/observability/alertmanager.yml" > "$H/.m16/alertmanager.yml"
  dc up -d --wait
  dc ps --format '{{.Service}}	{{.Status}}'
  echo "Alertmanager sends to http://host.docker.internal:$R_PORT/alert (the responder)"
}

down() { need_home; dc down -v --remove-orphans; }

deploy() {
  git -C "$P" switch -q main
  git -C "$P" pull -q --ff-only origin main
  dc up -d --wait inventory-api 2>&1 | grep -v -e '^ *Container .* Waiting' -e '^ *Container .* Healthy' || true
  echo "deployed main $(git -C "$P" log -1 --format=%h) to inventory-api: $(http_get "$INV/admin/faults" | python3 -c 'import json,sys; c=json.load(sys.stdin)["config"]; print("fault injection", "ON" if c["enabled"] else "off", "error_rate", c["error_rate"])')"
}
http_get() { python3 -c 'import sys,urllib.request; print(urllib.request.urlopen(sys.argv[1], timeout=5).read().decode())' "$1"; }

break_it() {
  need_home
  git -C "$P" switch -q main && git -C "$P" pull -q --ff-only origin main
  git -C "$P" switch -q -c teammate/load-test
  sed -i.bak -e 's/^FAULT_ENABLED=.*/FAULT_ENABLED=true/' -e 's/^FAULT_ERROR_RATE=.*/FAULT_ERROR_RATE=0.3/' "$P/deploy/inventory-api.env"
  rm -f "$P/deploy/inventory-api.env.bak"
  git -C "$P" -c user.name=Kabir -c user.email=kabir@northstar.invalid commit -q -am "inventory-api: fault injection on for the load test" -m "30% errors on reads, to see how orders-api retries."
  git -C "$P" switch -q main
  git -C "$P" -c user.name=Meera -c user.email=meera@northstar.invalid merge -q --no-ff teammate/load-test -m "Merge teammate/load-test" -m "Reviewed-by: Meera"
  git -C "$P" branch -q -D teammate/load-test
  git -C "$P" push -q origin main
  git -C "$P" log --oneline -3
  deploy
}

send_payload() {  # FILE -> one POST to the responder, prints the HTTP status and the reply
  python3 - "$1" "http://127.0.0.1:$R_PORT/alert" <<'PY'
import sys, urllib.request
body = open(sys.argv[1], "rb").read()
req = urllib.request.Request(sys.argv[2], data=body, headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=10) as r:
        print(r.status, r.read().decode())
except Exception as e:
    print("not sent:", e); sys.exit(1)
PY
}

storm() {
  need_home
  local n="${1:-20}" gap="${2:-3}" fp tmp out ok=0 started
  fp="storm-$(date +%s)"; started="$(utc)"
  tmp="$(mktemp)"
  sed "s/__FINGERPRINT__/$fp/g" "$H/alerts/storm.json" > "$tmp"
  echo "storm: $n notifications for one alert (fingerprint $fp), ${gap} s apart"
  for i in $(seq "$n"); do
    out="$(send_payload "$tmp" || true)"
    case "$out" in 202*) ok=$((ok + 1)) ;; esac
    printf '%2d/%d  %s\n' "$i" "$n" "$out"
    [ "$i" -lt "$n" ] && sleep "$gap"
  done
  rm -f "$tmp"
  echo "{\"fingerprint\": \"$fp\", \"sent\": $ok, \"tried\": $n, \"started_at\": \"$started\"}" >> "$H/.m16/storms.jsonl"
  echo "delivered $ok of $n"
}

alert() {
  need_home
  local src="${1:-$H/alerts/storm.json}" tmp; tmp="$(mktemp)"
  python3 - "$src" "$tmp" <<'PY'
import json, sys, time
d = json.load(open(sys.argv[1]))
for i, a in enumerate(d["alerts"]):
    a["fingerprint"] = f"alert-{int(time.time())}-{i}"
json.dump(d, open(sys.argv[2], "w"))
PY
  send_payload "$tmp"
  rm -f "$tmp"
}

prs() {
  need_home
  python3 - "$H/pulls" <<'PY'
import json, sys
from pathlib import Path
prs = sorted((json.loads(p.read_text()) for p in Path(sys.argv[1]).glob("PR-*.json")), key=lambda p: int(p["id"][3:]))
if not prs:
    print("no pull requests"); sys.exit()
print(f"{'PR':<6} {'STATE':<7} {'BRANCH':<20} {'INCIDENT':<9} OPENED")
for p in prs:
    print(f"{p['id']:<6} {p['state']:<7} {p['branch']:<20} {p['incident']:<9} {p['opened_at']}")
PY
}

review() {
  need_home
  local f sha branch; f="$(pr_file "${1:?usage: platform.sh review PR-n}")"
  branch="$(pr_field "$f" branch)"; sha="$(pr_field "$f" sha)"
  [ "$(pr_field "$f" state)" = open ] || { echo "$1 is $(pr_field "$f" state)" >&2; exit 1; }
  git -C "$P" fetch -q origin
  echo "== $1  $branch -> main   (opened $(pr_field "$f" opened_at))"
  git -C "$P" log -1 --format=%B "$sha"
  echo "== files"
  git -C "$P" diff --stat "origin/main...$sha"
  echo "== the change (incident evidence and report not shown: git -C $P show $sha -- incidents/)"
  git -C "$P" --no-pager diff "origin/main...$sha" -- . ':!incidents'
  echo "$sha" > "$H/.m16/reviewed-$1"
  echo "== nothing is merged. You reviewed ${sha:0:7}. To accept: labs/m16/platform.sh merge $1"
}

merge() {
  need_home
  local f sha branch reviewed; f="$(pr_file "${1:?usage: platform.sh merge PR-n}")"
  branch="$(pr_field "$f" branch)"; sha="$(pr_field "$f" sha)"
  [ "$(pr_field "$f" state)" = open ] || { echo "$1 is $(pr_field "$f" state)" >&2; exit 1; }
  reviewed="$(cat "$H/.m16/reviewed-$1" 2>/dev/null || true)"
  [ -n "$reviewed" ] || { echo "not merged: you have not reviewed $1. Run labs/m16/platform.sh review $1 first." >&2; exit 1; }
  git -C "$P" fetch -q origin
  [ "$(git -C "$P" rev-parse "origin/$branch")" = "$reviewed" ] || { echo "not merged: $branch changed since you reviewed it. Review it again." >&2; exit 1; }
  git -C "$P" switch -q main && git -C "$P" pull -q --ff-only origin main
  git -C "$P" merge -q --no-ff "$reviewed" -m "Merge $1: $(pr_field "$f" title)" -m "Reviewed-by: $(git -C "$P" config user.name)"
  git -C "$P" push -q origin main
  pr_set "$f" state=merged "merged_at=$(utc)" "reviewed_by=$(git -C "$P" config user.name)" "merge_sha=$(git -C "$P" rev-parse HEAD)"
  rm -f "$H/.m16/reviewed-$1"
  git -C "$P" log --oneline --graph -3
  deploy
}

close() {
  need_home
  local ids f
  if [ "${1:-}" = "--all" ]; then ids=$(cd "$H/pulls" && grep -l '"state": "open"' PR-*.json 2>/dev/null | sed 's/\.json$//' || true)
  else ids="${1:?usage: platform.sh close PR-n|--all}"; fi
  for id in $ids; do
    f="$(pr_file "$id")"
    git -C "$P" push -q origin --delete "$(pr_field "$f" branch)" 2>/dev/null || true
    pr_set "$f" state=closed "closed_at=$(utc)"
    echo "closed $id ($(pr_field "$f" branch))"
  done
}

status() {
  need_home
  python3 - "$PROM" "$INV" "$H" <<'PY'
import json, sys, urllib.request, urllib.parse
from pathlib import Path
prom, inv, home = sys.argv[1:4]
def get(url):
    try:
        return json.loads(urllib.request.urlopen(url, timeout=5).read())
    except Exception as e:
        return {"error": str(e)}
a = get(prom + "/api/v1/query?" + urllib.parse.urlencode({"query": 'ALERTS{alertname="InventoryHighErrorRate"}'}))
rows = a.get("data", {}).get("result", [])
print("alert InventoryHighErrorRate:", ", ".join(r["metric"]["alertstate"] for r in rows) or "not firing")
r = get(prom + "/api/v1/query?" + urllib.parse.urlencode({"query": '(sum(rate(inventory_api_requests_total{path=~"/api/.*",status=~"5.."}[1m])) or vector(0)) / sum(rate(inventory_api_requests_total{path=~"/api/.*"}[1m]))'}))
v = r.get("data", {}).get("result", [])
print("5xx ratio over 1m:", f"{float(v[0]['value'][1]):.3f}" if v else "no data")
c = get(inv + "/admin/faults")
print("inventory-api fault injection:", c.get("config", c))
prs = [json.loads(p.read_text()) for p in Path(home, "pulls").glob("PR-*.json")]
print("pull requests open:", sum(p["state"] == "open" for p in prs), "merged:", sum(p["state"] == "merged" for p in prs))
print("kill switch:", "ON" if Path(home, "STOP").exists() else "off")
PY
}

cmd="${1:-}"; shift || true
case "$cmd" in
  init) init "$@" ;;
  up) up ;;
  down) down ;;
  break) break_it ;;
  storm) storm "$@" ;;
  alert) alert "$@" ;;
  send) need_home; send_payload "${1:?usage: platform.sh send FILE}" ;;
  prs) prs ;;
  review) review "$@" ;;
  merge) merge "$@" ;;
  close) close "$@" ;;
  status) status ;;
  *) sed -n '2,24p' "$0"; exit 2 ;;
esac
