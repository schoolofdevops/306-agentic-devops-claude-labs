#!/usr/bin/env bash
# gitops.sh - Module 10's deployment path on your own machine: a Git remote Argo CD watches, a review and merge
# step for a person, and a kind cluster with Argo CD, Argo Rollouts and a small Prometheus.
#
#   labs/m10/gitops.sh init REPO       make the GitOps remote (a bare repository standing in for GitHub) from REPO's
#                                      main, protect its main (reviewed merges only, charts must lint) and add it
#                                      to REPO as the remote "gitops". REPO is your Northstar repository
#   labs/m10/gitops.sh review BRANCH   show what BRANCH changes against main (commits with their messages, files,
#                                      diff); nothing is merged. Records the commit you reviewed
#   labs/m10/gitops.sh merge BRANCH    merge the commit you reviewed into main with a Reviewed-by: line, push main
#                                      to the remote (refused if you have not reviewed it, or it changed since), and
#                                      ask Argo CD to read main now
#   labs/m10/gitops.sh images          build the images the module uses, from REPO: orders-api 0.1.0,
#                                      inventory-api 0.1.0 and 0.2.0 (the same code under a new version), the bad
#                                      build inventory-api 0.3.0 (40% of reads fail) and 0.4.0 (10%, for Your call),
#                                      both from fixtures/m10/bad-build
#   labs/m10/gitops.sh cluster         a kind cluster (m10-gitops; M10_CLUSTER=NAME names it otherwise) with Argo CD
#                                      v3.6.7 (core), Argo Rollouts v1.10.2, Prometheus v3.5.0 and a load generator;
#                                      loads the images and creates the Argo CD Application "northstar" (about 2.5 GB)
#   labs/m10/gitops.sh load on|off     start or stop the load generator (about 10 stock reads a second)
#   labs/m10/gitops.sh status          main on the remote, what Argo CD synced, and the pods
#   labs/m10/gitops.sh delete          remove the cluster and the remote (your repository keeps its commits)
#
# Everything this script makes lives in labs/m10/.gitops/ (ignored by Git) and in the kind cluster.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
G="$HERE/.gitops"
REMOTE="$G/northstar.git"
CLUSTER="${M10_CLUSTER:-m10-gitops}"
CTX="kind-$CLUSTER"
ARGOCD_VERSION=v3.6.7
ARGOCD_CORE="https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/core-install.yaml"
ROLLOUTS_VERSION=v1.10.2
ROLLOUTS_INSTALL="https://github.com/argoproj/argo-rollouts/releases/download/$ROLLOUTS_VERSION/install.yaml"
KIND_NODE=kindest/node:v1.35.0   # pinned: newer kind releases default to newer Kubernetes
IMAGES=(northstar/orders-api:0.1.0 northstar/inventory-api:0.1.0 northstar/inventory-api:0.2.0 northstar/inventory-api:0.3.0 northstar/inventory-api:0.4.0)
k() { kubectl --context "$CTX" "$@"; }

repo() {
  [ -s "$G/repo-path" ] || { echo "run labs/m10/gitops.sh init REPO first" >&2; exit 2; }
  cat "$G/repo-path"
}

init() {
  local r="${1:?usage: gitops.sh init REPO}"
  r="$(cd "$r" && pwd)"
  git -C "$r" rev-parse -q --verify main >/dev/null || { echo "$r has no branch main" >&2; exit 2; }
  rm -rf "$G"; mkdir -p "$G"
  git clone -q --bare --single-branch --branch main "$r" "$REMOTE"
  cp "$HERE/gitops/pre-receive" "$REMOTE/hooks/pre-receive"
  echo "$r" > "$G/repo-path"
  git -C "$r" remote remove gitops 2>/dev/null || true
  git -C "$r" remote add gitops "$REMOTE"
  git -C "$r" fetch -q gitops
  echo "remote: labs/m10/.gitops/northstar.git (main protected by hooks/pre-receive)"
  echo "added to $r as the remote 'gitops'"
  git -C "$REMOTE" log --oneline -1 main
}

reviewed_file() { echo "$G/reviewed-$(echo "$1" | tr '/' '_')"; }

review() {
  local branch="${1:?usage: gitops.sh review BRANCH}" r; r="$(repo)"
  git -C "$r" rev-parse -q --verify "refs/heads/$branch" >/dev/null || { echo "no branch $branch in $r" >&2; exit 2; }
  git -C "$r" fetch -q gitops
  local sha; sha="$(git -C "$r" rev-parse "$branch")"
  if [ -z "$(git -C "$r" rev-list "gitops/main..$branch")" ]; then
    echo "$branch has no commits that are not on main: nothing to review (did the commit land on another branch? git log --oneline --all -5)" >&2
    exit 1
  fi
  echo "== commits on $branch that are not on main (the message is the change-risk note)"
  git -C "$r" log --format='--- %h %an%n%B' "gitops/main..$branch"
  echo "== files changed"
  git -C "$r" diff --stat "gitops/main...$branch"
  echo "== the diff"
  git -C "$r" --no-pager diff "gitops/main...$branch"
  echo "$sha" > "$(reviewed_file "$branch")"
  echo "== nothing is merged. You reviewed ${sha:0:7}. To accept: labs/m10/gitops.sh merge $branch"
}

merge() {
  local branch="${1:?usage: gitops.sh merge BRANCH}" r reviewed now; r="$(repo)"
  reviewed="$(cat "$(reviewed_file "$branch")" 2>/dev/null || true)"
  now="$(git -C "$r" rev-parse -q --verify "refs/heads/$branch" || true)"
  [ -n "$now" ] || { echo "no branch $branch in $r" >&2; exit 2; }
  [ -n "$reviewed" ] || { echo "not merged: you have not reviewed $branch. Run labs/m10/gitops.sh review $branch first." >&2; exit 1; }
  [ "$reviewed" = "$now" ] || { echo "not merged: $branch is now ${now:0:7}, you reviewed ${reviewed:0:7}. Review it again." >&2; exit 1; }
  [ -z "$(git -C "$r" status --porcelain --untracked-files=no)" ] || { echo "not merged: $r has uncommitted changes; commit or stash them first" >&2; exit 1; }
  git -C "$r" fetch -q gitops
  git -C "$r" switch -q main
  git -C "$r" merge -q --ff-only gitops/main
  git -C "$r" merge --no-ff -q "$reviewed" -m "Merge $branch" -m "Reviewed-by: $(git -C "$r" config user.name || echo person)"
  git -C "$r" push -q gitops main
  rm -f "$(reviewed_file "$branch")"
  git -C "$r" log --oneline --graph -3
  # Argo CD looks at the remote every 3 minutes; tell it to look now
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
    k -n argocd annotate application northstar argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 \
      && echo "asked Argo CD to read main now (it would within 3 minutes on its own)"
  fi
}

images() {
  local r; r="$(repo)"
  docker build -q -t northstar/orders-api:0.1.0 "$r/orders-api" >/dev/null
  docker build -q -t northstar/inventory-api:0.1.0 "$r/inventory-api" >/dev/null
  docker tag northstar/inventory-api:0.1.0 northstar/inventory-api:0.2.0
  docker build -q -t northstar/inventory-api:0.3.0 "$ROOT/fixtures/m10/bad-build" >/dev/null
  docker build -q -t northstar/inventory-api:0.4.0 --build-arg ERROR_RATE=0.1 "$ROOT/fixtures/m10/bad-build" >/dev/null
  docker image ls --format '{{.Repository}}:{{.Tag}}  {{.ID}}' | grep '^northstar/' | sort
}

cluster() {
  [ -d "$REMOTE" ] || { echo "run labs/m10/gitops.sh init REPO first" >&2; exit 2; }
  local free; free="$(docker run --rm alpine:3.21 free -m | awk '/^Mem:/ {print $7}')"
  if [ "${free:-0}" -lt 2500 ]; then
    echo "Docker has ${free} MB available; this cluster needs about 2500. Not starting." >&2; exit 1
  fi
  for i in "${IMAGES[@]}"; do docker image inspect "$i" >/dev/null 2>&1 || { echo "missing image $i: run labs/m10/gitops.sh images first" >&2; exit 1; }; done
  local cfg; cfg="$(mktemp)"
  sed "s|__REMOTE__|$REMOTE|" "$HERE/cluster/kind.yaml" > "$cfg"
  kind create cluster --name "$CLUSTER" --image "$KIND_NODE" --config "$cfg"; rm -f "$cfg"
  echo "loading the images into the node"
  kind load docker-image --name "$CLUSTER" "${IMAGES[@]}"
  echo "installing Argo CD $ARGOCD_VERSION (core install) and mounting the remote into the repo-server"
  k create namespace argocd
  k apply -n argocd --server-side --force-conflicts -f "$ARGOCD_CORE" >/dev/null
  k -n argocd patch deployment argocd-repo-server --patch-file "$HERE/cluster/repo-server-mount.yaml"
  k wait --for condition=established --timeout=60s crd/appprojects.argoproj.io crd/applications.argoproj.io
  k apply -f "$HERE/cluster/default-project.yaml"
  echo "installing Argo Rollouts $ROLLOUTS_VERSION (its CRDs are too big for a client-side apply)"
  k create namespace argo-rollouts
  k apply -n argo-rollouts --server-side --force-conflicts -f "$ROLLOUTS_INSTALL" >/dev/null
  echo "installing Prometheus and the load generator"
  k apply -f "$HERE/cluster/prometheus.yaml" -f "$HERE/cluster/loadgen.yaml" >/dev/null
  k -n argocd rollout status deployment --timeout=300s
  k -n argocd rollout status statefulset --timeout=300s
  k -n argo-rollouts rollout status deployment --timeout=300s
  k -n monitoring rollout status deployment --timeout=300s
  echo "creating the Argo CD Application northstar (it reads main on the remote)"
  k apply -f "$HERE/cluster/northstar-app.yaml"
  echo "the first sync takes 1 to 3 minutes; watch it with: kubectl --context $CTX -n northstar get pods -w"
}

load() {
  case "${1:-}" in
    on) k -n loadgen scale deployment loadgen --replicas=1 ;;
    off) k -n loadgen scale deployment loadgen --replicas=0 ;;
    *) echo "usage: gitops.sh load on|off" >&2; exit 2 ;;
  esac
}

status() {
  [ -d "$REMOTE" ] && { echo "remote main:"; git -C "$REMOTE" log --format='  %h %an: %s' main -3; }
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
    echo "Argo CD northstar: $(k -n argocd get application northstar -o jsonpath='{.status.sync.status} at {.status.sync.revisions[0]}, health {.status.health.status}' 2>/dev/null)"
    k -n northstar get pods 2>/dev/null || true
  else
    echo "no cluster $CLUSTER"
  fi
}

case "${1:-}" in
  init) shift; init "$@" ;;
  review) shift; review "$@" ;;
  merge) shift; merge "$@" ;;
  images) images ;;
  cluster) cluster ;;
  load) shift; load "$@" ;;
  status) status ;;
  delete)
    kind delete cluster --name "$CLUSTER" 2>/dev/null || true
    r="$(cat "$G/repo-path" 2>/dev/null || true)"
    [ -n "$r" ] && git -C "$r" remote remove gitops 2>/dev/null || true
    rm -rf "$G"; echo "removed the cluster $CLUSTER and labs/m10/.gitops" ;;
  *) sed -n '2,24p' "$0"; exit 2 ;;
esac
