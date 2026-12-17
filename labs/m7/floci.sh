#!/usr/bin/env bash
# Start, stop or check Floci 2.7.0, the local AWS emulator M7 uses instead of an AWS account.
#   labs/m7/floci.sh start            the native binary from checkers/m7/tools.sh --floci; no Docker needed
#   labs/m7/floci.sh start --docker   the floci/floci:2.7.0 image instead, capped at 256 MB of memory
#   labs/m7/floci.sh status | stop
# RDS and EC2 run in Floci's mock mode: a database or an instance is a record, not a container, so nothing is
# started in Docker and the Docker socket is not shared. A mock host that asks for a public address gets one from
# 203.0.113.0/24, which routes nowhere (without it Floci records none, and every plan wants to replace the hosts).
# Everything is kept in memory: stop wipes it.
# Listens on http://localhost:4566 (the AWS API) and 9169 (instance metadata).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="$ROOT/.tools/floci"; BIN="$ROOT/.tools/bin/floci-aws"; NAME=m7-floci
mkdir -p "$RUN"
FLOCI_ENV=(FLOCI_SERVICES_RDS_MOCK=true FLOCI_SERVICES_EC2_MOCK=true FLOCI_SERVICES_EC2_MOCK_PUBLIC_ADDRESSES=documentation FLOCI_SERVICES_UI_ENABLED=false FLOCI_STORAGE_MODE=memory)

up() { for _ in $(seq 1 30); do curl -fs http://localhost:4566/_floci/health >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }

case "${1:-status}" in
  start)
    if curl -fs http://localhost:4566/_floci/health >/dev/null 2>&1; then echo "Floci already answers on :4566"; exit 0; fi
    if [[ "${2:-}" == "--docker" ]]; then
      docker run -d --name "$NAME" --memory 256m -p 4566:4566 $(printf -- '-e %s ' "${FLOCI_ENV[@]}") floci/floci:2.7.0 >/dev/null
      echo docker > "$RUN/mode"
    else
      [[ -x "$BIN" ]] || { echo "no Floci binary: run checkers/m7/tools.sh --floci first" >&2; exit 1; }
      cd "$RUN"
      env "${FLOCI_ENV[@]}" FLOCI_DOCKER_DOCKER_HOST=unix:///nonexistent/docker.sock nohup "$BIN" > "$RUN/floci.log" 2>&1 &
      echo $! > "$RUN/floci.pid"
      echo native > "$RUN/mode"
    fi
    up || { echo "Floci did not answer within 30 s; see $RUN/floci.log" >&2; exit 1; }
    echo "Floci $(curl -fs http://localhost:4566/_floci/health | sed 's/.*"version":"\([^"]*\)".*/\1/') answers on http://localhost:4566 ($(cat "$RUN/mode"); RDS and EC2 in mock mode)"
    ;;
  status)
    if curl -fs http://localhost:4566/_floci/health >/dev/null 2>&1; then echo "Floci answers on :4566 ($(cat "$RUN/mode" 2>/dev/null || echo 'not started by this script'))"; else echo "Floci is not running"; fi
    ;;
  stop)
    if [[ "$(cat "$RUN/mode" 2>/dev/null)" == docker ]]; then
      docker rm -f "$NAME" >/dev/null 2>&1 || true
    elif [[ -f "$RUN/floci.pid" ]]; then
      pid="$(cat "$RUN/floci.pid")"
      # stop only the process this script started, and only if it is still Floci
      if ps -p "$pid" -o comm= 2>/dev/null | grep -q floci; then kill "$pid"; for _ in $(seq 1 10); do ps -p "$pid" >/dev/null || break; sleep 1; done; fi
    fi
    rm -f "$RUN/floci.pid" "$RUN/mode"
    echo "Floci stopped (its in-memory resources are gone)"
    ;;
  *) echo "usage: $0 start [--docker] | status | stop" >&2; exit 2 ;;
esac
