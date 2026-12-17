#!/usr/bin/env bash
# Verify one service's chart the Northstar way, without a cluster:
#   helm lint with each values file, the prod render through kubeconform and the house policy.
# Usage: verify.sh <chart-dir> [release-name]     (run from the repository root)
# Needs helm; uses conftest and kubeconform when they are on PATH and says so when they are not.
set -uo pipefail
chart="${1:?usage: verify.sh <chart-dir> [release-name]}"
name="${2:-$(basename "$chart")}"
here="$(cd "$(dirname "$0")/.." && pwd)"
status=0
for v in "$chart"/values-dev.yaml "$chart"/values-prod.yaml; do
  [[ -f "$v" ]] || { echo "MISSING $v"; status=1; continue; }
  helm lint "$chart" -f "$v" >/dev/null 2>&1 && echo "ok   helm lint -f $(basename "$v")" || { echo "FAIL helm lint -f $(basename "$v")"; helm lint "$chart" -f "$v" | grep -E 'ERROR|WARNING'; status=1; }
done
out="$(mktemp -d)/$name-prod.yaml"
if helm template "$name" "$chart" -f "$chart/values-prod.yaml" > "$out" 2>/dev/null; then
  echo "ok   helm template (prod) -> $out"
else
  echo "FAIL helm template (prod)"; exit 1
fi
if command -v kubeconform >/dev/null; then
  kubeconform -strict -summary -kubernetes-version 1.35.0 "$out" || status=1
else
  echo "SKIP kubeconform not on PATH"
fi
if command -v conftest >/dev/null; then
  conftest test --combine --no-color --policy "$here/policy" "$out" || status=1
else
  echo "SKIP conftest not on PATH: check the rendered YAML against the checklist in SKILL.md by reading it"
fi
exit $status
