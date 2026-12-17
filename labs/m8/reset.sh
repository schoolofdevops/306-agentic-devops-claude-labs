#!/usr/bin/env bash
# Put Module 8 back to its start. It DELETES work: the local application's containers AND its database volume
# (docker compose down -v), every uncommitted change, every untracked file (git clean -fd), and every commit on
# main after the m8-start tag (git reset --hard). Your other branches and your GitHub repository are not touched:
# push main with --force yourself if you want the remote to match (the command is printed).
#   labs/m8/reset.sh ~/northstar --dry-run    # print what would be lost, change nothing
#   labs/m8/reset.sh ~/northstar              # reset
set -euo pipefail
REPO="${1:?usage: reset.sh <your northstar repository> [--dry-run]}"
DRY="${2:-}"
[[ -d "$REPO/.git" ]] || { echo "$REPO is not a Git repository" >&2; exit 1; }
git -C "$REPO" rev-parse -q --verify m8-start >/dev/null || { echo "no m8-start tag in $REPO" >&2; exit 1; }
running=""
if [[ -f "$REPO/compose.yaml" ]] && command -v docker >/dev/null && docker compose -f "$REPO/compose.yaml" ps -q 2>/dev/null | grep -q .; then
  running=yes
fi
if [[ "$DRY" == "--dry-run" ]]; then
  echo "would be lost by a reset of $REPO:"
  show() { if [[ -n "$1" ]]; then sed 's/^/    /' <<<"$1"; else echo "    (none)"; fi; }
  echo "- uncommitted changes and untracked files:"; show "$(git -C "$REPO" status --short)"
  echo "- commits on main after m8-start:"; show "$(git -C "$REPO" log --oneline m8-start..main)"
  [[ -n "$running" ]] && echo "- the running compose application and its database volume"
  others="$(git -C "$REPO" branch --format='%(refname:short)' | grep -vx main | tr '\n' ' ' || true)"
  echo "other branches are kept: ${others:-(none)}"
  exit 0
fi
if [[ -n "$running" ]]; then
  docker compose -f "$REPO/compose.yaml" down -v >/dev/null 2>&1 && echo "local application stopped (docker compose down -v)"
fi
git -C "$REPO" checkout -q main && git -C "$REPO" reset -q --hard m8-start && git -C "$REPO" clean -qfd
echo "repository reset to m8-start ($(git -C "$REPO" log -1 --format=%h))"
echo "to reset GitHub too: git -C $REPO push --force origin main"
