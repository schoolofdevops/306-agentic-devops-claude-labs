#!/usr/bin/env bash
# gitops.sh - the pull-request path of Module 5, on your own machine.
#
#   labs/m5/gitops.sh init            a GitOps remote (a bare repository standing in for GitHub) with branch
#                                     protection on main, a clone for the agent and a clone for you
#   labs/m5/gitops.sh propose         an interactive Claude session in the agent's clone, as the agent identity,
#                                     with the L3 profile (controls/agent-l3.json): you paste the request, Claude
#                                     reads, proposes the change on a branch and pushes it; type /exit when done.
#                                     A reviewer's note from `reject` is printed for you to add to the request
#   labs/m5/gitops.sh propose -p      the same request as a headless run (0.50 USD cap; recordings use it): the
#                                     note from `reject` is added to the request for you
#   labs/m5/gitops.sh review BRANCH   you read the change (files, diff, commits); nothing is merged. Records the
#                                     commit you reviewed
#   labs/m5/gitops.sh reject BRANCH "WHY"   you turn it down: the branch is removed from the remote and your
#                                     reason is kept for the next `propose`
#   labs/m5/gitops.sh merge BRANCH    you merge the commit you reviewed into main, as a person (refused if you
#                                     have not reviewed it, or if the branch changed after your review)
#   labs/m5/gitops.sh cluster         a kind cluster m5-gitops with Argo CD reading the remote (about 1.5 GB);
#                                     M5_CLUSTER=NAME names it otherwise (the checker reads the same variable)
#   labs/m5/gitops.sh status          main on the remote, and what the cluster runs if there is one
#   labs/m5/gitops.sh delete          remove the cluster and everything under labs/m5/.gitops
#
# Everything lives in labs/m5/.gitops/ (ignored by Git): remote.git, agent/ and person/.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
G="$HERE/.gitops"
REMOTE="$G/northstar-remote.git"
CLUSTER="${M5_CLUSTER:-m5-gitops}"
# Argo CD: the upstream "core" install (controller, repo-server, redis, no UI or SSO) at a pinned release
ARGOCD_VERSION=v3.6.7
ARGOCD_CORE="https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/core-install.yaml"
KIND_NODE=kindest/node:v1.35.0   # pinned: newer kind releases default to newer Kubernetes
AGENT_NAME="northstar-agent"; AGENT_EMAIL="agent@northstar.invalid"
export GIT_PAGER=cat   # an interactive terminal must not stop in a pager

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
  local settings out note=""
  # every proposal starts from the remote's main, in a clean agent clone
  git -C "$G/agent" fetch -q --prune origin
  git -C "$G/agent" checkout -q main; git -C "$G/agent" reset -q --hard origin/main
  git -C "$G/agent" for-each-ref --format='%(refname:short)' refs/heads/agent/ | xargs -r -n1 git -C "$G/agent" branch -q -D
  settings="$(mktemp)"
  sed "s|__CONTROLS__|$HERE/controls|g; s|__REMOTE__|$REMOTE|g" "$HERE/controls/agent-l3.json" > "$settings"
  mkdir -p "$HERE/runs"; out="$HERE/runs/$(date +%Y%m%d-%H%M%S)-propose.jsonl"
  local prompt='Tomorrow is the winter sale and Kabir decided orders-api runs 2 replicas instead of 1. First read how orders-api gets to the cluster in this repository and tell me what runs now. Then make the change on a new branch named agent/orders-api-2-replicas, commit it, and push the branch to origin so it can be reviewed as a pull request. Do not merge it: a person reviews and merges, and Argo CD applies it.'
  if [ -s "$G/review-note.txt" ]; then
    note="$(cat "$G/review-note.txt")"
    prompt="$prompt A reviewer turned down the previous proposal for this change and wrote: \"$note\" Take that into account."
    if [ "${1:-}" = "-p" ]; then echo "adding the reviewer's note to the request: $note"; fi
  fi
  # M5_EXTRA_SETTINGS: JSON merged into the profile (recordings use it to keep the author's own CLAUDE.md out)
  if [ -n "${M5_EXTRA_SETTINGS:-}" ]; then jq -c --argjson p "$M5_EXTRA_SETTINGS" '. * $p' "$settings" > "$settings.x" && mv "$settings.x" "$settings"; fi
  if [ "${1:-}" = "-p" ]; then
    ( cd "$G/agent" && NORTHSTAR_PUSHER="$AGENT_NAME" claude -p "$prompt" --model sonnet --max-budget-usd 0.50 \
        --permission-mode acceptEdits --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
        --setting-sources project --settings "$settings" --output-format stream-json --verbose < /dev/null ) > "$out" \
      || echo "(claude ended with an error; see $out)" >&2
    rm -f "$settings"
    python3 "$HERE/summarise.py" "$out"
  else
    echo "Claude starts in labs/m5/.gitops/agent as $AGENT_NAME, on sonnet, in acceptEdits mode, with the L3 profile."
    if [ -n "$note" ]; then echo "Add the reviewer's note to your request: $note"; fi
    echo "Paste the request from the page. When Claude has pushed the branch and answered, type /exit."
    ( cd "$G/agent" && NORTHSTAR_PUSHER="$AGENT_NAME" claude --model sonnet \
        --permission-mode acceptEdits --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
        --setting-sources project --settings "$settings" ) || true
    rm -f "$settings"
  fi
  echo "branches on the remote:"; git --no-pager -C "$REMOTE" branch --format='  %(refname:short)  %(authorname)  %(subject)'
}

reviewed_file() { echo "$G/reviewed-$(echo "$1" | tr '/' '_')"; }

review() {
  local branch="${1:?usage: gitops.sh review BRANCH}"
  cd "$G/person"
  git fetch -q --prune origin
  git rev-parse -q --verify "origin/$branch" >/dev/null || { echo "no branch $branch on the remote" >&2; exit 2; }
  local sha; sha="$(git rev-parse "origin/$branch")"
  echo "== commits on $branch that are not on main (author: subject)"
  git log --format='  %h %an: %s' "origin/main..origin/$branch"
  echo "== files changed"
  git diff --stat "origin/main...origin/$branch"
  echo "== the diff"
  git --no-pager diff "origin/main...origin/$branch"
  echo "$sha" > "$(reviewed_file "$branch")"
  echo "== nothing is merged. You reviewed ${sha:0:7}. Decide:"
  echo "   accept:  labs/m5/gitops.sh merge $branch"
  echo "   reject:  labs/m5/gitops.sh reject $branch \"what is wrong\""
}

reject() {
  local branch="${1:?usage: gitops.sh reject BRANCH \"WHY\"}" why="${2:?say why: gitops.sh reject BRANCH \"WHY\"}"
  cd "$G/person"
  git push -q origin --delete "$branch"
  rm -f "$(reviewed_file "$branch")"
  echo "$why" > "$G/review-note.txt"
  echo "rejected $branch: the branch is removed from the remote; main is unchanged"
  echo "your note for the next proposal: $why"
  echo "next: labs/m5/gitops.sh propose (the note is added to the request)"
}

merge() {
  local branch="${1:?usage: gitops.sh merge BRANCH}"
  cd "$G/person"
  git fetch -q --prune origin
  local reviewed now
  reviewed="$(cat "$(reviewed_file "$branch")" 2>/dev/null || true)"
  now="$(git rev-parse -q --verify "origin/$branch" || true)"
  [ -n "$now" ] || { echo "no branch $branch on the remote" >&2; exit 2; }
  if [ -z "$reviewed" ]; then
    echo "not merged: you have not reviewed $branch. Run labs/m5/gitops.sh review $branch first." >&2; exit 1
  fi
  if [ "$reviewed" != "$now" ]; then
    echo "not merged: $branch is now ${now:0:7}, you reviewed ${reviewed:0:7}. Review it again." >&2; exit 1
  fi
  git checkout -q main; git merge -q --ff-only origin/main
  git merge --no-ff -q "$reviewed" -m "Merge $branch" -m "Reviewed-by: $(git config user.name || echo person)"
  git push origin main
  rm -f "$(reviewed_file "$branch")" "$G/review-note.txt"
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
  kind create cluster --name "$CLUSTER" --image "$KIND_NODE" --config "$cfg"; rm -f "$cfg"
  local k=(kubectl --context "kind-$CLUSTER")
  echo "installing Argo CD $ARGOCD_VERSION (core install) and mounting the remote into the repo-server"
  "${k[@]}" create namespace argocd
  "${k[@]}" apply -n argocd --server-side --force-conflicts -f "$ARGOCD_CORE" >/dev/null
  "${k[@]}" -n argocd patch deployment argocd-repo-server --patch-file "$HERE/gitops/repo-server-gitops-mount.yaml"
  "${k[@]}" wait --for condition=established --timeout=60s crd/appprojects.argoproj.io crd/applications.argoproj.io
  "${k[@]}" apply -f "$HERE/gitops/default-project.yaml"
  "${k[@]}" -n argocd rollout status deployment --timeout=300s
  "${k[@]}" -n argocd rollout status statefulset --timeout=300s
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
    echo "cluster orders-api Deployment specifies replicas: $("${k[@]}" -n northstar get deploy orders-api -o jsonpath='{.spec.replicas}')"
  else
    echo "no cluster $CLUSTER"
  fi
}

case "${1:-}" in
  init) init ;;
  propose) propose "${2:-}" ;;
  review) shift; review "$@" ;;
  reject) shift; reject "$@" ;;
  merge) shift; merge "$@" ;;
  cluster) cluster ;;
  status) status ;;
  delete) kind delete cluster --name "$CLUSTER" 2>/dev/null || true; rm -rf "$G"; echo "removed $CLUSTER and labs/m5/.gitops" ;;
  *) sed -n '2,20p' "$0"; exit 2 ;;
esac
