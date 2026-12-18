#!/bin/sh
# The fleet's health record: once a second, the HTTP status of /healthz through the load balancer (what customers
# see) and on each host. One line a second on stdout; fleet.sh status and the checker read it with docker logs.
#   2026-12-18T06:01:10Z lb=200 web1=200 web2=200 web3=200
while :; do
  line="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  for h in lb web1 web2 web3; do
    c="$(curl -s -o /dev/null -m 1 -w '%{http_code}' "http://$h/healthz" 2>/dev/null)"
    line="$line $h=${c:-000}"
  done
  echo "$line"
  sleep 1
done
