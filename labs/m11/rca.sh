#!/usr/bin/env bash
# rca.sh - Module 11's incidents, on the Northstar you shipped in Module 10.
#
#   labs/m11/rca.sh up REPO         the Module 10 platform again, plus what an investigation reads: the GitOps remote
#                                   from REPO's main (labs/m10/gitops.sh init), the images (gitops.sh images, plus
#                                   inventory-api 0.5.0 for incident 2), a kind cluster (m11-rca; M11_CLUSTER=NAME
#                                   names it otherwise) with Argo CD, Argo Rollouts, the load generator, Prometheus
#                                   with four alert rules on 127.0.0.1:30090 (PROMETHEUS_PORT), and a read-only
#                                   identity for the investigator, written to labs/m11/.secrets/rca-reader.kubeconfig
#                                   (never printed). About 2.5 GB of Docker memory, 5 to 8 minutes
#   labs/m11/rca.sh warmup          a broken Deployment in the namespace warmup, for the pod-level warm-up
#   labs/m11/rca.sh start 1|2|3     start an incident. 1 and 2 are changes a teammate merges to main on the GitOps
#                                   remote (reviewed, like yours); 3 is not a change at all. Waits until the alert
#                                   fires and prints it. What was planted is kept in labs/m11/.state/, unread
#   labs/m11/rca.sh alerts          the alerts firing now, with the time each one started (UTC)
#   labs/m11/rca.sh truth 1|2|3     what really happened in that incident. Grade the report first
#   labs/m11/rca.sh review BRANCH   labs/m10/gitops.sh review and merge, pointed at this cluster: a person reviews
#   labs/m11/rca.sh merge BRANCH    and merges a fix (a revert) the same way as in Module 10
#   labs/m11/rca.sh status          main on the remote, Argo CD, the pods with their image
#   labs/m11/rca.sh delete          remove the cluster, the remote, the credentials and the incident records
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
M10="$ROOT/labs/m10"
CLUSTER="${M11_CLUSTER:-m11-rca}"
CTX="kind-$CLUSTER"
PROMETHEUS_PORT="${PROMETHEUS_PORT:-30090}"
PROM="http://127.0.0.1:$PROMETHEUS_PORT"
SECRETS="$HERE/.secrets"
STATE="$HERE/.state"
REMOTE="$M10/.gitops/northstar.git"
ARGOCD_CORE="https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/core-install.yaml"
ROLLOUTS_INSTALL="https://github.com/argoproj/argo-rollouts/releases/download/v1.10.2/install.yaml"
KIND_NODE=kindest/node:v1.35.0
IMAGES=(northstar/orders-api:0.1.0 northstar/inventory-api:0.1.0 northstar/inventory-api:0.2.0 northstar/inventory-api:0.5.0)
TEAMMATE_NAME=Meera
TEAMMATE_EMAIL=meera@northstar.invalid
REVIEWER=Kabir
k() { kubectl --context "$CTX" "$@"; }
gitops() { M10_CLUSTER="$CLUSTER" "$M10/gitops.sh" "$@"; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

repo() {
  [ -s "$M10/.gitops/repo-path" ] || { echo "run labs/m11/rca.sh up REPO first" >&2; exit 2; }
  cat "$M10/.gitops/repo-path"
}

prom_query() {  # prom_query EXPR -> JSON result list
  curl -sfG "$PROM/api/v1/query" --data-urlencode "query=$1" | jq -c '.data.result'
}

wait_alert() {  # wait_alert NAME TIMEOUT_SECONDS
  local name="$1" limit="$2" t=0 n q
  q='ALERTS{alertstate="firing",alertname="'"$name"'"}'
  printf 'waiting for the alert %s (up to %s s) ' "$name" "$limit"
  while [ "$t" -lt "$limit" ]; do
    n="$(prom_query "$q" | jq 'length' || true)"
    if [ "${n:-0}" -gt 0 ]; then
      echo; alerts; return 0
    fi
    sleep 10; t=$((t + 10)); printf '.'
  done
  echo; echo "the alert $name did not fire within $limit s: run labs/m11/rca.sh status" >&2; return 1
}

alerts() {
  local out
  out="$(curl -sf "$PROM/api/v1/alerts" | jq -r '.data.alerts[] | select(.state=="firing")
    | "FIRING  \(.labels.alertname)  since \(.activeAt | sub("\\.[0-9]+Z$"; "Z"))  \(.labels.pod // "")  \(.annotations.summary)"')"
  if [ -n "$out" ]; then echo "$out" | sort -k4; else echo "no alerts firing"; fi
}

load_image() {
  kind load docker-image --name "$CLUSTER" "$1" >/dev/null 2>&1 && return 0
  # containerd image store: import this machine's platform only
  docker save --platform "linux/$(docker version --format '{{.Server.Arch}}')" "$1" \
    | docker exec -i "$CLUSTER-control-plane" ctr --namespace=k8s.io images import --snapshotter=overlayfs - >/dev/null
}

images() {
  local r tmp; r="$(repo)"
  gitops images >/dev/null 2>&1
  tmp="$(mktemp -d)"
  cp -R "$r/inventory-api/." "$tmp/"
  cp "$ROOT/fixtures/m11/cache-build/cache.go" "$tmp/cmd/server/cache.go"
  docker build -q -t northstar/inventory-api:0.5.0 -f "$ROOT/fixtures/m11/cache-build/Dockerfile" "$tmp" >/dev/null 2>&1
  rm -rf "$tmp"
  docker image ls --format '{{.Repository}}:{{.Tag}}  {{.ID}}' | grep '^northstar/' | sort
}

write_kubeconfig() {
  mkdir -p "$SECRETS"; chmod 700 "$SECRETS"
  local server ca token
  server="$(k config view --raw --minify -o jsonpath='{.clusters[0].cluster.server}')"
  ca="$(k config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
  token="$(k -n monitoring create token rca-reader --duration 24h)"
  (umask 077; cat > "$SECRETS/rca-reader.kubeconfig" <<KCFG
apiVersion: v1
kind: Config
clusters:
  - name: $CLUSTER
    cluster: {server: "$server", certificate-authority-data: "$ca"}
users:
  - name: rca-reader
    user: {token: "$token"}
contexts:
  - name: rca-reader
    context: {cluster: $CLUSTER, user: rca-reader, namespace: northstar}
current-context: rca-reader
KCFG
  )
  unset token
}

up() {
  local r="${1:?usage: rca.sh up REPO}"
  r="$(cd "$r" && pwd)"
  kind get clusters 2>/dev/null | grep -qx "$CLUSTER" && { echo "cluster $CLUSTER exists: labs/m11/rca.sh delete first" >&2; exit 1; }
  # gitops init replaces labs/m10/.gitops: refuse while that remote holds commits that REPO's main does not have
  if [ -d "$REMOTE" ]; then
    local only
    only="$(git -C "$r" fetch -q "$REMOTE" main 2>/dev/null && git -C "$r" rev-list FETCH_HEAD --not main | wc -l | tr -d ' ')" || only="?"
    if [ "$only" != "0" ]; then
      echo "labs/m10/.gitops/northstar.git has ${only} commit(s) on main that $r's main does not have." >&2
      echo "up replaces that remote. First: cd $r && git fetch gitops && git switch main && git merge --ff-only gitops/main" >&2
      exit 1
    fi
  fi
  local free; free="$(docker run --rm alpine:3.21 free -m | awk '/^Mem:/ {print $7}')"
  if [ "${free:-0}" -lt 2500 ]; then echo "Docker has ${free} MB available; this cluster needs about 2500. Not starting." >&2; exit 1; fi
  echo "==> the GitOps remote, from $r"
  gitops init "$r"
  echo "==> images (orders-api 0.1.0, inventory-api 0.1.0, 0.2.0, and 0.5.0 for incident 2)"
  images
  echo "==> kind cluster $CLUSTER (Prometheus on 127.0.0.1:$PROMETHEUS_PORT)"
  local cfg; cfg="$(mktemp)"
  sed -e "s|__REMOTE__|$REMOTE|" -e "s|__PROMETHEUS_PORT__|$PROMETHEUS_PORT|" "$HERE/cluster/kind.yaml" > "$cfg"
  kind create cluster --name "$CLUSTER" --image "$KIND_NODE" --config "$cfg" >/dev/null 2>&1; rm -f "$cfg"
  for i in "${IMAGES[@]}"; do load_image "$i"; done
  echo "==> Argo CD v3.6.7 (core), Argo Rollouts v1.10.2, Prometheus with the alert rules, the load generator"
  k create namespace argocd >/dev/null
  k apply -n argocd --server-side --force-conflicts -f "$ARGOCD_CORE" >/dev/null
  k -n argocd patch deployment argocd-repo-server --patch-file "$M10/cluster/repo-server-mount.yaml" >/dev/null
  # a CRD created a moment ago may have no status yet, and kubectl wait then fails at once: retry
  for _ in $(seq 1 30); do
    k wait --for condition=established --timeout=60s crd/appprojects.argoproj.io crd/applications.argoproj.io >/dev/null 2>&1 && break
    sleep 2
  done
  k apply -f "$M10/cluster/default-project.yaml" >/dev/null
  k create namespace argo-rollouts >/dev/null
  k apply -n argo-rollouts --server-side --force-conflicts -f "$ROLLOUTS_INSTALL" >/dev/null
  k apply -f "$HERE/cluster/prometheus.yaml" -f "$HERE/cluster/rca-reader.yaml" -f "$M10/cluster/loadgen.yaml" >/dev/null
  k -n argocd rollout status deployment --timeout=300s >/dev/null
  k -n argocd rollout status statefulset --timeout=300s >/dev/null
  k -n argo-rollouts rollout status deployment --timeout=300s >/dev/null
  k -n monitoring rollout status deployment --timeout=300s >/dev/null
  k apply -f "$M10/cluster/northstar-app.yaml" >/dev/null
  echo "==> the first sync (1 to 3 minutes)"
  local t=0 s=""
  while [ "$t" -lt 360 ]; do
    s="$(k -n argocd get application northstar -o jsonpath='{.status.sync.status}/{.status.health.status}' 2>/dev/null || true)"
    [ "$s" = "Synced/Healthy" ] && break
    sleep 10; t=$((t + 10))
  done
  echo "Argo CD northstar: $s"
  write_kubeconfig
  mkdir -p "$STATE"
  echo "==> ready"
  echo "Prometheus: $PROM   read-only kubeconfig: labs/m11/.secrets/rca-reader.kubeconfig"
  k -n northstar get pods
}

warmup() {
  k create namespace warmup --dry-run=client -o yaml | k apply -f - >/dev/null
  k -n warmup apply -f "$ROOT/platform/troublesim/set01/05-configmap-mount-error.yaml"
  echo "the Deployment configmap-mount-test in the namespace warmup will not start; ask why"
}

teammate_merge() {  # teammate_merge BRANCH SUBJECT BODY EDIT_FUNCTION -> prints the merge sha
  local branch="$1" subject="$2" body="$3" edit="$4" w
  w="$(mktemp -d)"
  git clone -q "$REMOTE" "$w/repo"
  (
    cd "$w/repo"
    git switch -q -c "$branch"
    "$edit"
    git add -A
    git -c user.name="$TEAMMATE_NAME" -c user.email="$TEAMMATE_EMAIL" commit -q -m "$subject" -m "$body"
    git switch -q main
    git -c user.name="$REVIEWER" -c user.email="kabir@northstar.invalid" \
      merge --no-ff -q "$branch" -m "Merge $branch" -m "Reviewed-by: $REVIEWER"
    git push -q origin main 2>/dev/null
    git rev-parse HEAD; git rev-parse "$branch"
  )
  rm -rf "$w"
  k -n argocd annotate application northstar argocd.argoproj.io/refresh=normal --overwrite >/dev/null
}

edit_incident1() { git rm -q deploy/charts/inventory-api/templates/service.yaml; }
edit_incident2() {
  local f=deploy/charts/inventory-api/values-dev.yaml
  if command -v yq >/dev/null 2>&1; then yq -i '.image.tag = "0.5.0"' "$f"
  else sed -i.bak -E 's/^(  tag: ).*/\1"0.5.0"/' "$f" && rm -f "$f.bak"; fi
}

record() {  # record N JSON
  mkdir -p "$STATE"; echo "$2" > "$STATE/incident-$1.json"
}

healthy_or_exit() {
  local s; s="$(k -n argocd get application northstar -o jsonpath='{.status.sync.status}/{.status.health.status}')"
  [ "$s" = "Synced/Healthy" ] || { echo "Argo CD northstar is $s: fix the last incident first (the guide's revert), then start the next" >&2; exit 1; }
}

start() {
  local n="${1:?usage: rca.sh start 1|2|3}" out merge commit t0
  case "$n" in
    1)
      healthy_or_exit
      t0="$(utc)"
      out="$(teammate_merge tidy-inventory-chart \
        "inventory-api: the chart no longer creates its Service (the platform ingress owns it now)" \
        "$(printf 'Blast radius: none for customers; the platform repository creates the inventory-api Service, so the chart stops creating a second one.\nRoll back: git revert -m 1 <merge> on main, reviewed and merged like any change.\nChecks: helm lint, helm template.')" \
        edit_incident1)"
      merge="$(echo "$out" | sed -n 1p)"; commit="$(echo "$out" | sed -n 2p)"
      record 1 "$(jq -nc --arg m "$merge" --arg c "$commit" --arg t "$t0" \
        '{incident:1, kind:"change", merge:$m, commit:$c, started:$t,
          truth:"A teammate merge deleted the inventory-api Service from the chart. Argo CD pruned it. Stock reads could no longer find inventory-api (no DNS name), and orders-api stopped being ready because its readiness check asks inventory-api. The pods were fine the whole time.",
          fix:"Revert the merge on main (review and merge); Argo CD creates the Service again."}')"
      echo "a teammate merged a change to main at $t0"
      wait_alert StockReadsStopped 300 ;;
    2)
      healthy_or_exit
      t0="$(utc)"
      out="$(teammate_merge release-0.5.0 \
        "Release inventory-api 0.5.0: stock lookups served from an in-memory cache" \
        "$(printf 'Blast radius: inventory-api, 4 pods; the canary serves 25%% first and the analysis judges errors and traffic before 100%%.\nRoll back: git revert -m 1 <merge> on main; Argo Rollouts aborts a failed canary on its own.\nChecks: helm lint; the inventory team load-tested 0.5.0 for 2 minutes with no errors.')" \
        edit_incident2)"
      merge="$(echo "$out" | sed -n 1p)"; commit="$(echo "$out" | sed -n 2p)"
      record 2 "$(jq -nc --arg m "$merge" --arg c "$commit" --arg t "$t0" \
        '{incident:2, kind:"change", merge:$m, commit:$c, started:$t,
          truth:"Release 0.5.0 added a cache warmer that loads about 160 KB a second and never evicts. Every 0.5.0 pod grows from about 10 MB until it reaches its 64 Mi limit, about 5 to 6 minutes after it starts, and is OOMKilled; then it starts again and grows again. 0.2.0 ran flat at about 10 MB. The canary passed because it judged errors over the first minute, before memory ran out. The limit is not the cause: 128 Mi would only double the time to the next kill.",
          fix:"Revert the release on main (back to 0.2.0)."}')"
      echo "a teammate merged a change to main at $t0; the canary runs first (about 2 minutes)"
      wait_alert InventoryApiRestarted 720 ;;
    3)
      healthy_or_exit
      local pod cid pid
      pod="$(k -n northstar get pods -l app=inventory-api --sort-by=.metadata.creationTimestamp -o jsonpath='{.items[0].metadata.name}')"
      cid="$(k -n northstar get pod "$pod" -o jsonpath='{.status.containerStatuses[0].containerID}' | sed 's|.*://||')"
      pid="$(docker exec "$CLUSTER-control-plane" crictl inspect --output go-template --template '{{.info.pid}}' "$cid")"
      t0="$(utc)"
      # Pause the process from the node. Nothing in Kubernetes, Git, the logs or the metrics records this: the pod
      # simply stops answering until its liveness probe has it restarted.
      docker exec "$CLUSTER-control-plane" kill -STOP "$pid"
      record 3 "$(jq -nc --arg p "$pod" --arg t "$t0" \
        '{incident:3, kind:"none", pod:$p, started:$t,
          truth:"Someone with access to the node paused the inventory-api process in this pod (kill -STOP). No source the investigator can read records that: no change in Git, no release, no OOM, no error in its logs. The pod stopped answering, its probes timed out, the kubelet restarted the container, and it was fine again. The right report says inconclusive and names the evidence that would have settled it (node and kubelet records, a process dump or profile taken during the hang, an audit of who was on the node).",
          fix:"Nothing to roll back. The learning is what to record next time."}')"
      echo "incident 3 started at $t0"
      wait_alert InventoryApiTargetDown 180
      printf 'waiting for the pod to be restarted '
      local t=0
      while [ "$t" -lt 180 ]; do
        [ "$(k -n northstar get pod "$pod" -o jsonpath='{.status.containerStatuses[0].restartCount}')" -gt 0 ] && break
        sleep 5; t=$((t + 5)); printf '.'
      done
      echo; echo "the pod $pod was restarted; investigate now" ;;
    *) echo "usage: rca.sh start 1|2|3" >&2; exit 2 ;;
  esac
}

truth() {
  local n="${1:?usage: rca.sh truth 1|2|3}" f="$STATE/incident-$1.json"
  [ -s "$f" ] || { echo "incident $n was not started here" >&2; exit 1; }
  jq -r '"incident \(.incident), started \(.started)\n" + (if .kind == "change" then "the change: merge \(.merge[0:7]) (commit \(.commit[0:7]))\n" else "the change: none\n" end) + "what happened: \(.truth)\nthe fix: \(.fix)"' "$f"
}

status() {
  [ -d "$REMOTE" ] && { echo "remote main:"; git -C "$REMOTE" log --format='  %h %an: %s' main -4; }
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
    echo "Argo CD northstar: $(k -n argocd get application northstar -o jsonpath='{.status.sync.status} at {.status.sync.revisions[0]}, health {.status.health.status}' 2>/dev/null)"
    k -n northstar get pods -o custom-columns='POD:.metadata.name,READY:.status.containerStatuses[0].ready,RESTARTS:.status.containerStatuses[0].restartCount,IMAGE:.spec.containers[0].image' 2>/dev/null || true
  else
    echo "no cluster $CLUSTER"
  fi
}

case "${1:-}" in
  up) shift; up "$@" ;;
  images) images ;;
  warmup) warmup ;;
  start) shift; start "$@" ;;
  alerts) alerts ;;
  truth) shift; truth "$@" ;;
  review|merge) gitops "$@" ;;
  status) status ;;
  kubeconfig) write_kubeconfig; echo "wrote labs/m11/.secrets/rca-reader.kubeconfig (valid 24 hours)" ;;
  delete)
    gitops delete
    rm -rf "$SECRETS" "$STATE"
    echo "removed labs/m11/.secrets and labs/m11/.state" ;;
  *) sed -n '2,24p' "$0"; exit 2 ;;
esac
