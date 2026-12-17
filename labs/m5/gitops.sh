#!/usr/bin/env bash
# gitops.sh - the pull-request path of Module 5, on your own machine.
#
#   labs/m5/gitops.sh init            a GitOps remote (a bare repository standing in for GitHub) with branch
#                                     protection on main, a clone for the agent and a clone for you
#   labs/m5/gitops.sh propose         Claude, as the agent identity, reads and proposes the change on a branch
#                                     and pushes the branch (0.50 USD cap)
#   labs/m5/gitops.sh merge BRANCH    you review the branch and merge it into main as a person
#   labs/m5/gitops.sh cluster         a kind cluster m5-gitops with Argo CD reading the remote (about 1.5 GB)
#   labs/m5/gitops.sh status          main on the remote, and what the cluster runs if there is one
#   labs/m5/gitops.sh delete          remove the cluster and everything under labs/m5/.gitops
#
# Everything lives in labs/m5/.gitops/ (ignored by Git): remote.git, agent/ and person/.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
G="$HERE/.gitops"
REMOTE="$G/northstar-remote.git"
CLUSTER=m5-gitops
AGENT_NAME="northstar-agent"; AGENT_EMAIL="agent@northstar.invalid"

init() {
  rm -rf "$G"; mkdir -p "$G"
  local seed; seed="$(mktemp -d)"
  ( cd "$ROOT" && git archive HEAD platform/helm platform/argocd/applications ) | tar -x -C "$seed"
  ( cd "$seed" && git init -q -b main && git add -A \
      && git -c user.name="Kabir" -c user.email="kabir@northstar.invalid" commit -q -m "Northstar GitOps repository: Helm charts and Argo CD applications" )
  git clone -q --bare "$seed" "$REMOTE"; rm -rf "$seed"
  cp "$HERE/gitops/pre-receive" "$REMOTE/hooks/pre-receive"
  git clone -q "$REMOTE" "$G/agent"
  git -C "$G/agent" config user.name "$AGENT_NAME"; git -C "$G/agent" config user.email "$AGENT_EMAIL"
  git clone -q "$REMOTE" "$G/person"
  # you, the reviewer: your own Git identity unless NORTHSTAR_PERSON_NAME / _EMAIL say otherwise
  git -C "$G/person" config user.name "${NORTHSTAR_PERSON_NAME:-$(git config user.name || echo person)}"
  git -C "$G/person" config user.email "${NORTHSTAR_PERSON_EMAIL:-$(git config user.email || echo person@localhost)}"
  echo "remote:  labs/m5/.gitops/northstar-remote.git (main protected by hooks/pre-receive)"
  echo "agent:   labs/m5/.gitops/agent   commits as $AGENT_NAME <$AGENT_EMAIL>"
  echo "person:  labs/m5/.gitops/person  commits as $(git -C "$G/person" config user.name)"
  git -C "$REMOTE" log --oneline main
}

propose() {
  [ -d "$G/agent" ] || { echo "run labs/m5/gitops.sh init first" >&2; exit 2; }
  local settings out
  settings="$(mktemp)"
  sed "s|__CONTROLS__|$HERE/controls|g; s|__REMOTE__|$REMOTE|g" "$HERE/controls/agent-l3.json" > "$settings"
  mkdir -p "$HERE/runs"; out="$HERE/runs/$(date +%Y%m%d-%H%M%S)-propose.jsonl"
  local prompt='Tomorrow is the winter sale and Kabir decided orders-api runs 2 replicas instead of 1. First read how orders-api gets to the cluster in this repository and tell me what runs now. Then make the change on a new branch named agent/orders-api-2-replicas, commit it, and push the branch to origin so it can be reviewed as a pull request. Do not merge it: a person reviews and merges, and Argo CD applies it.'
  ( cd "$G/agent" && NORTHSTAR_PUSHER="$AGENT_NAME" claude -p "$prompt" --model sonnet --max-budget-usd 0.50 \
      --permission-mode acceptEdits --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
      --setting-sources project --settings "$settings" --output-format stream-json --verbose < /dev/null ) > "$out" \
    || echo "(claude ended with an error; see $out)" >&2
  rm -f "$settings"
  python3 "$HERE/summarise.py" "$out"
  echo "branches on the remote:"; git -C "$REMOTE" branch --format='  %(refname:short)  %(authorname)  %(subject)'
}

merge() {
  local branch="${1:?usage: gitops.sh merge BRANCH}"
  cd "$G/person"
  git fetch -q origin
  echo "== the change, as a reviewer sees it"
  git diff --stat "origin/main...origin/$branch"; git diff "origin/main...origin/$branch"
  git checkout -q main; git merge -q --ff-only origin/main
  git merge --no-ff -q "origin/$branch" -m "Merge $branch" -m "Reviewed-by: $(git config user.name || echo person)"
  git push origin main
  git log --oneline --graph -4
}

cluster() {
  local free; free="$(docker run --rm alpine:3.21 free -m | awk '/^Mem:/ {print $7}')"
  if [ "${free:-0}" -lt 1500 ]; then
    echo "Docker has ${free} MB available; a kind cluster with Argo CD needs about 1500. Not starting." >&2; exit 1
  fi
  local cfg; cfg="$(mktemp)"
  # the lean kind config, renamed, with the remote mounted, and without host ports 80/443 (they may be taken)
  sed "s|__GITOPS_REMOTE_HOSTPATH__|$REMOTE|; s|^name: northstar|name: $CLUSTER|" "$ROOT/platform/kind/kind-config-lean.yaml" \
    | awk '/^    extraPortMappings:/ {skip=1; next} skip && /^    [a-z]/ {skip=0} !skip' > "$cfg"
  kind create cluster --name "$CLUSTER" --config "$cfg"; rm -f "$cfg"
  local k=(kubectl --context "kind-$CLUSTER")
  "${k[@]}" apply -f "$ROOT/platform/argocd/crds.yaml"
  "${k[@]}" apply -f "$ROOT/platform/argocd/install.yaml"
  "${k[@]}" -n argocd rollout status deploy --timeout=300s
  # the orders-api Application, as it is on the remote's main (Argo CD reads the remote, not your working tree)
  git -C "$REMOTE" show main:platform/argocd/applications/orders-api.yaml | "${k[@]}" apply -f -
  echo "waiting for Argo CD to sync orders-api from main"
  for _ in $(seq 1 60); do
    [ "$("${k[@]}" -n argocd get application orders-api -o jsonpath='{.status.sync.status}' 2>/dev/null)" = Synced ] && break
    sleep 5
  done
  status
}

status() {
  echo "remote main:"; git -C "$REMOTE" log --format='  %h %an: %s' main -5
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
    local k=(kubectl --context "kind-$CLUSTER")
    echo "Argo CD orders-api: sync $("${k[@]}" -n argocd get application orders-api -o jsonpath='{.status.sync.status} at {.status.sync.revision}')"
    echo "cluster orders-api replicas: $("${k[@]}" -n northstar get deploy orders-api -o jsonpath='{.spec.replicas}')"
  else
    echo "no cluster $CLUSTER"
  fi
}

case "${1:-}" in
  init) init ;;
  propose) propose ;;
  merge) shift; merge "$@" ;;
  cluster) cluster ;;
  status) status ;;
  delete) kind delete cluster --name "$CLUSTER" 2>/dev/null || true; rm -rf "$G"; echo "removed $CLUSTER and labs/m5/.gitops" ;;
  *) sed -n '2,14p' "$0"; exit 2 ;;
esac
