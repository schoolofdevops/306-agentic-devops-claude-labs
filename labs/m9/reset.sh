#!/usr/bin/env bash
# Put Module 9 back to its start. It DELETES work: the running stack AND its data (database, metrics, Grafana:
# docker compose down -v), every uncommitted change, every untracked file (git clean -fd), every commit on main after
# the m9-start tag (git reset --hard), and the module's work branch `observability` (git branch -D). Ignored files
# (.secrets/) and your other branches are kept.
#   labs/m9/reset.sh ~/northstar --dry-run    # print what would be lost, change nothing
#   labs/m9/reset.sh ~/northstar              # reset
set -euo pipefail
REPO="${1:?usage: reset.sh <your northstar repository> [--dry-run]}"
DRY="${2:-}"
[[ -d "$REPO/.git" ]] || { echo "$REPO is not a Git repository" >&2; exit 1; }
git -C "$REPO" rev-parse -q --verify m9-start >/dev/null || { echo "no m9-start tag in $REPO" >&2; exit 1; }
files=(-f "$REPO/compose.yaml")
[[ -f "$REPO/compose.observability.yaml" ]] && files+=(-f "$REPO/compose.observability.yaml")
running=""
if [[ -f "$REPO/compose.yaml" ]] && command -v docker >/dev/null && docker compose "${files[@]}" ps -q 2>/dev/null | grep -q .; then
  running=yes
fi
if [[ "$DRY" == "--dry-run" ]]; then
  echo "would be lost by a reset of $REPO:"
  show() { if [[ -n "$1" ]]; then sed 's/^/    /' <<<"$1"; else echo "    (none)"; fi; }
  echo "- uncommitted changes and untracked files:"; show "$(git -C "$REPO" status --short)"
  echo "- commits on main after m9-start:"; show "$(git -C "$REPO" log --oneline m9-start..main)"
  if git -C "$REPO" rev-parse -q --verify observability >/dev/null; then
    echo "- the branch observability, deleted with its commits:"; show "$(git -C "$REPO" log --oneline m9-start..observability)"
  fi
  [[ -n "$running" ]] && echo "- the running stack and its data (database, metrics, Grafana)"
  others="$(git -C "$REPO" branch --format='%(refname:short)' | grep -vx -e main -e observability | tr '\n' ' ' || true)"
  echo "other branches are kept: ${others:-(none)}"
  exit 0
fi
if [[ -n "$running" ]]; then
  docker compose "${files[@]}" down -v --remove-orphans >/dev/null 2>&1 && echo "stack stopped (docker compose down -v)"
fi
git -C "$REPO" checkout -q -f main && git -C "$REPO" reset -q --hard m9-start && git -C "$REPO" clean -qfd
git -C "$REPO" branch -q -D observability 2>/dev/null && echo "branch observability deleted"
echo "repository reset to m9-start ($(git -C "$REPO" log -1 --format=%h))"
