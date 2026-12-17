#!/usr/bin/env bash
# Put Module 7 back to its start: stop Floci (which empties it), delete the local Terraform state, plans and
# provider folders in your Northstar repository, and return the repository to the commit tagged m7-start.
#   labs/m7/reset.sh ~/northstar
# It never touches a real AWS account. If you applied to AWS, run `terraform destroy` in infra/envs/aws and
# `python3 -m checkers.m7.check teardown --live aws` first: deleting a state file does not delete what it lists.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="${1:?usage: reset.sh <your northstar repository>}"
[[ -d "$REPO/.git" ]] || { echo "$REPO is not a Git repository" >&2; exit 1; }
if [[ -f "$REPO/infra/envs/aws/terraform.tfstate" ]] && grep -q '"mode": "managed"' "$REPO/infra/envs/aws/terraform.tfstate"; then
  echo "infra/envs/aws/terraform.tfstate still lists AWS resources: destroy them first (see the header of this script)" >&2; exit 1
fi
"$HERE/floci.sh" stop
find "$REPO/infra" \( -name .terraform -type d -prune -o -name 'terraform.tfstate*' -o -name tfplan -o -name 'plan*.json' -o -name .terraform.lock.hcl \) -print 2>/dev/null \
  | while read -r p; do rm -rf "$p"; done
if git -C "$REPO" rev-parse -q --verify m7-start >/dev/null; then
  git -C "$REPO" checkout -q main && git -C "$REPO" reset -q --hard m7-start && git -C "$REPO" clean -qfd
  echo "repository reset to m7-start ($(git -C "$REPO" log -1 --format=%h))"
else
  echo "no m7-start tag in $REPO: state files removed, Git left alone"
fi
