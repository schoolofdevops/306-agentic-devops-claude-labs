#!/usr/bin/env bash
# DESTRUCTIVE. Put Module 7 back to its start: stop Floci (which empties it), delete the local Terraform state,
# saved plans and provider folders under infra/ in your Northstar repository, then `git reset --hard m7-start` and
# `git clean -fd`: every commit after the tag on main, every uncommitted change and every untracked file in the
# repository is gone. Commit or copy anything you want to keep first.
#   labs/m7/reset.sh ~/northstar
# It never calls AWS. It refuses to run while a state file under infra/ (other than the Floci root's) still lists
# resources, because deleting a state file does not delete what it lists: run `terraform destroy` there and
# `python3 -m checkers.m7.check teardown --live aws` first. It cannot see resources whose state is kept elsewhere
# (a remote backend, another folder): check those yourself.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="${1:?usage: reset.sh <your northstar repository>}"
[[ -d "$REPO/.git" ]] || { echo "$REPO is not a Git repository" >&2; exit 1; }
live=$([[ -d "$REPO/infra" ]] && find "$REPO/infra" -name terraform.tfstate -not -path '*/envs/floci/*' -not -path '*/.terraform/*' 2>/dev/null \
  | while read -r f; do grep -q '"mode": "managed"' "$f" && echo "${f#"$REPO"/}"; done || true)
if [[ -n "$live" ]]; then
  echo "these state files still list resources: destroy them first (see the header of this script)" >&2
  echo "$live" >&2; exit 1
fi
"$HERE/floci.sh" stop
if [[ -d "$REPO/infra" ]]; then
  find "$REPO/infra" \( -name .terraform -type d -prune -o -name 'terraform.tfstate*' -o -name '*tfplan' -o -name '*plan*.json' -o -name .terraform.lock.hcl -o -name floci_override.tf \) -print \
    | while read -r p; do rm -rf "$p"; done
fi
if git -C "$REPO" rev-parse -q --verify m7-start >/dev/null; then
  git -C "$REPO" checkout -q main && git -C "$REPO" reset -q --hard m7-start && git -C "$REPO" clean -qfd
  echo "repository reset to m7-start ($(git -C "$REPO" log -1 --format=%h))"
else
  echo "no m7-start tag in $REPO: state files and plans removed, Git left alone"
fi
