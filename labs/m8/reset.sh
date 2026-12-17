#!/usr/bin/env bash
# Put Module 8 back to its start: stop the local application if compose started it, and return the repository
# to the commit tagged m8-start (main, and a clean tree). Your GitHub repository is not touched: push main with
# --force yourself if you want the remote to match (the command is printed).
#   labs/m8/reset.sh ~/northstar
set -euo pipefail
REPO="${1:?usage: reset.sh <your northstar repository>}"
[[ -d "$REPO/.git" ]] || { echo "$REPO is not a Git repository" >&2; exit 1; }
if [[ -f "$REPO/compose.yaml" ]] && command -v docker >/dev/null && docker compose -f "$REPO/compose.yaml" ps -q 2>/dev/null | grep -q .; then
  docker compose -f "$REPO/compose.yaml" down -v >/dev/null 2>&1 && echo "local application stopped (docker compose down)"
fi
git -C "$REPO" rev-parse -q --verify m8-start >/dev/null || { echo "no m8-start tag in $REPO" >&2; exit 1; }
git -C "$REPO" checkout -q main && git -C "$REPO" reset -q --hard m8-start && git -C "$REPO" clean -qfd
echo "repository reset to m8-start ($(git -C "$REPO" log -1 --format=%h))"
echo "to reset GitHub too: git -C $REPO push --force origin main"
