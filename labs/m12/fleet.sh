#!/usr/bin/env bash
# fleet.sh - Module 12's host fleet: three Ubuntu 24.04 hosts with SSH and nginx behind a load balancer, the team's
# apt mirror with this week's updates, and a health record of every second. Docker Compose project m12-fleet.
#
#   labs/m12/fleet.sh up REPO     make two SSH keys in labs/m12/.secrets/ (never printed): ops (sudo; a person runs
#                                 the window with it) and audit (no sudo; Claude reads with it); build and start the
#                                 fleet; write REPO/fleet/inventory.ini (ops) and REPO/fleet/audit.ini (audit),
#                                 and REPO/fleet/.gitignore (keeps both out of Git) if there is none.
#                                 About 1 to 2 minutes the first time
#   labs/m12/fleet.sh status [M]  the health of the last M minutes (default 5), one mark per 10 seconds, then now
#   labs/m12/fleet.sh versions    the northstar packages on each host, held packages, reboot flags (read as root)
#   labs/m12/fleet.sh reset       the three hosts back to their start state (new containers), a new health record
#   labs/m12/fleet.sh down        stop and remove the fleet; with --all also the images and the keys
#
# Ports, on 127.0.0.1: SSH 2221-2223 (FLEET_SSH_PORT_1..3), the storefront 18080 (FLEET_LB_PORT), the load
# balancer's stats page 18404 (FLEET_STATS_PORT).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SECRETS="$HERE/.secrets"
STATE="$HERE/.state"
HOSTS=(web1 web2 web3)
export COMPOSE_PROJECT_NAME="${M12_PROJECT:-m12-fleet}"
dc() { docker compose -f "$HERE/fleet/compose.yaml" "$@"; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
cid() { dc ps -q "$1"; }
asroot() { local h="$1"; shift; docker exec "$(cid "$h")" "$@"; }

keys() {
  mkdir -p "$SECRETS/pub" && chmod 700 "$SECRETS"
  for u in ops audit; do
    [ -f "$SECRETS/${u}_key" ] || ssh-keygen -q -t ed25519 -N '' -C "m12-$u" -f "$SECRETS/${u}_key"
    cp "$SECRETS/${u}_key.pub" "$SECRETS/pub/$u.pub"
  done
}

inventory() {  # inventory REPO
  local repo="$1" p
  mkdir -p "$repo/fleet"
  for kind in ops audit; do
    local f="$repo/fleet/inventory.ini"; [ "$kind" = audit ] && f="$repo/fleet/audit.ini"
    {
      if [ "$kind" = ops ]; then
        echo "# The fleet, as the ops account (sudo). A person runs the maintenance window with this inventory."
      else
        echo "# The fleet, as the audit account (no sudo). Read-only work: what is installed, what is pending."
      fi
      echo "# Written by labs/m12/fleet.sh up; the hosts are containers on 127.0.0.1."
      echo "[web]"
      for i in 1 2 3; do
        p="FLEET_SSH_PORT_$i"; echo "web$i ansible_port=${!p:-222$i}"
      done
      echo
      echo "[web:vars]"
      echo "ansible_host=127.0.0.1"
      echo "ansible_user=$kind"
      echo "ansible_ssh_private_key_file=$SECRETS/${kind}_key"
      echo "ansible_ssh_common_args=-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
      echo "ansible_python_interpreter=/usr/bin/python3"
      echo "storefront_url=http://127.0.0.1:${FLEET_LB_PORT:-18080}"
    } > "$f"
  done
  # the inventories hold this machine's key paths: keep them out of the repository's commits
  [ -f "$repo/fleet/.gitignore" ] || printf '%s\n' \
    "# Written by labs/m12/fleet.sh up for your machine (paths to its SSH keys)" inventory.ini audit.ini \
    > "$repo/fleet/.gitignore"
  echo "$repo" > "$STATE/repo-path"
}

wait_ready() {
  local h t
  for h in "${HOSTS[@]}"; do
    for t in $(seq 60); do
      if asroot "$h" sh -c 'curl -sf -o /dev/null http://127.0.0.1/healthz && pidof sshd >/dev/null && ls /var/lib/apt/lists/ | grep -q mirror_._Packages' 2>/dev/null; then
        break
      fi
      [ "$t" = 60 ] && { echo "$h did not become ready; see: docker compose -p $COMPOSE_PROJECT_NAME logs $h" >&2; exit 1; }
      sleep 1
    done
  done
}

fresh_record() {  # wait until the load balancer serves, then start a new health record (a new watch container)
  local t
  for t in $(seq 30); do
    asroot web1 curl -sf -o /dev/null -m 1 http://lb/healthz 2>/dev/null && break
    [ "$t" = 30 ] && { echo "the load balancer did not serve /healthz; see: docker compose -p $COMPOSE_PROJECT_NAME logs lb" >&2; exit 1; }
    sleep 1
  done
  dc up -d --force-recreate --no-deps watch 2>&1 | tail -n 1
  utc > "$STATE/reset-at"
}

marks() {  # health strip from docker logs of watch: marks MINUTES
  local minutes="${1:-5}"
  docker logs --since "${minutes}m" "$(cid watch)" 2>/dev/null | awk -v slot=10 '
    function bucket(ts,   h, m, s) { h=substr(ts,12,2); m=substr(ts,15,2); s=substr(ts,18,2); return int((h*3600+m*60+s)/slot) }
    NF >= 5 {
      b = bucket($1); if (first == "") { first = b; t0 = substr($1,12,8) } last = b; tl = substr($1,12,8)
      for (i = 2; i <= NF; i++) { split($i, kv, "="); n = kv[1]; seen[n]=1
        if (kv[2] == "200") ok[n, b]++; else bad[n, b]++ }
      now = $0
    }
    END {
      if (first == "") { print "no health record yet"; exit }
      printf "health, one mark per 10 s (# every check passed, x at least one failed)\n"
      printf "%-6s %s to %s UTC\n", "", t0, tl
      split("lb web1 web2 web3", order, " ")
      for (k = 1; k <= 4; k++) { n = order[k]; line = ""
        for (b = first; b <= last; b++) line = line ((n, b) in bad ? "x" : ((n, b) in ok ? "#" : " "))
        printf "%-6s %s\n", n, line }
      split(now, f, " "); healthy = 0; status = ""
      for (i = 2; i <= 5; i++) { split(f[i], kv, "="); status = status " " kv[1] " " kv[2]; if (i > 2 && kv[2] == "200") healthy++ }
      printf "now (%s):%s  (%d of 3 hosts healthy)\n", substr(f[1],12,8), status, healthy
    }'
}

cmd_up() {
  local repo="${1:-}"
  [ -n "$repo" ] && [ -d "$repo" ] || { echo "usage: fleet.sh up REPO (your Northstar repository)" >&2; exit 2; }
  repo="$(cd "$repo" && pwd)"
  mkdir -p "$STATE"
  echo "==> SSH keys in labs/m12/.secrets (ops: sudo, for the window; audit: no sudo, for reading)"
  keys
  echo "==> build the images (mirror and host) and start the fleet"
  local t
  for t in mirror host; do
    docker build -q --target "$t" -t "northstar/fleet-$t:m12" "$HERE/fleet" >/dev/null 2>"$STATE/build-$t.log" \
      || { cat "$STATE/build-$t.log" >&2; exit 1; }
  done
  dc up -d --quiet-pull 2>&1 | grep -vE '^\s*$' | tail -n 8
  echo "==> wait for SSH, nginx and the package lists on each host"
  wait_ready
  fresh_record >/dev/null
  inventory "$repo"
  echo "==> ready"
  echo "inventories: $repo/fleet/inventory.ini (ops), $repo/fleet/audit.ini (audit)"
  echo "storefront: http://127.0.0.1:${FLEET_LB_PORT:-18080}/   load balancer stats: http://127.0.0.1:${FLEET_STATS_PORT:-18404}/"
  dc ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
}

cmd_status() { marks "${1:-5}"; }

cmd_versions() {
  local h
  printf '%-5s %-22s %-22s %-22s %-22s %s\n' HOST northstar-web northstar-nginx-conf northstar-baseline HELD REBOOT
  for h in "${HOSTS[@]}"; do
    asroot "$h" sh -c '
      v() { dpkg-query -W -f="\${Version}" "$1" 2>/dev/null || echo -; }
      held="$(apt-mark showhold | tr "\n" " ")"; [ -n "$held" ] || held=-
      reboot=no; [ -f /var/run/reboot-required ] && reboot=yes
      printf "%-5s %-22s %-22s %-22s %-22s %s\n" "$(hostname)" "$(v northstar-web)" "$(v northstar-nginx-conf)" "$(v northstar-baseline)" "$held" "$reboot"'
  done
}

cmd_reset() {
  mkdir -p "$STATE"
  echo "==> the hosts back to their start state (new containers from the image); a new health record"
  dc up -d --force-recreate --no-deps web1 web2 web3 2>&1 | tail -n 3
  wait_ready
  dc up -d --force-recreate --no-deps lb 2>&1 | tail -n 1
  fresh_record
  echo "reset at $(cat "$STATE/reset-at")"
}

cmd_down() {
  if [ "${1:-}" = --all ]; then
    dc down -v 2>&1 | tail -n 2
    docker image rm northstar/fleet-host:m12 northstar/fleet-mirror:m12 >/dev/null 2>&1 || true
    rm -rf "$SECRETS" "$STATE"
    echo "removed the fleet, its two images (fleet-host, fleet-mirror), labs/m12/.secrets and labs/m12/.state"
  else
    dc down -v 2>&1 | tail -n 2
    echo "removed the fleet (the images and keys stay; --all removes them)"
  fi
}

case "${1:-}" in
  up) shift; cmd_up "$@" ;;
  status) shift; cmd_status "$@" ;;
  versions) cmd_versions ;;
  reset) cmd_reset ;;
  down) shift; cmd_down "$@" ;;
  *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
