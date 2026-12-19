#!/usr/bin/env bash
# setup.sh: the Module 3 start state, in one command. Run it again to reset.
#
#   labs/m3/setup.sh            create (or reset) the m3-northstar kind cluster: inventory-api from the Helm chart,
#                               a shopper that sends it traffic, Prometheus and Grafana, two read-only identities
#                               for Claude, and then the incident (a change made by hand, outside Git)
#   labs/m3/setup.sh status     what is running, and where the credential files are
#   labs/m3/setup.sh --delete   delete the cluster and the credential files
#
# Credentials go to labs/m3/.secrets/ (git-ignored, mode 600). Nothing is printed.
# Ports: PROMETHEUS_PORT (default 30090) and GRAFANA_PORT (default 30300) on 127.0.0.1.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

CLUSTER=m3-northstar
CTX="kind-$CLUSTER"
NS=northstar
SECRETS=labs/m3/.secrets
PROMETHEUS_PORT="${PROMETHEUS_PORT:-30090}"
GRAFANA_PORT="${GRAFANA_PORT:-30300}"
BASELINE_SECONDS="${M3_BASELINE_SECONDS:-90}"
IMAGE=northstar/inventory-api:m3
K="kubectl --context $CTX"

say() { echo "==> $*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "missing tool: $1 (see the Module 1 setup page)" >&2; exit 1; }; }

case "${1:-}" in
  --delete)
    kind delete cluster --name "$CLUSTER"
    rm -rf "$SECRETS"
    echo "deleted cluster $CLUSTER and $SECRETS"
    exit 0 ;;
  status)
    $K get pods -A -l 'app.kubernetes.io/name=inventory-api' -o wide 2>/dev/null || { echo "no cluster $CLUSTER: run labs/m3/setup.sh"; exit 1; }
    $K -n monitoring get pods
    echo "Prometheus: http://localhost:$PROMETHEUS_PORT   Grafana: http://localhost:$GRAFANA_PORT"
    ls -l "$SECRETS" 2>/dev/null | sed 1d | awk '{print "  " $1 "  " $NF}'
    exit 0 ;;
  "") ;;
  *) echo "usage: labs/m3/setup.sh [status|--delete]" >&2; exit 2 ;;
esac

for t in docker kind kubectl helm jq curl openssl; do need "$t"; done

# 1. The cluster: one node, two ports mapped to 127.0.0.1.
if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  say "create kind cluster $CLUSTER (Prometheus on :$PROMETHEUS_PORT, Grafana on :$GRAFANA_PORT)"
  cfg="$(mktemp)"; trap 'rm -f "$cfg"' EXIT
  sed -e "s/__PROMETHEUS_PORT__/$PROMETHEUS_PORT/" -e "s/__GRAFANA_PORT__/$GRAFANA_PORT/" labs/m3/cluster/kind.yaml > "$cfg"
  kind create cluster --name "$CLUSTER" --config "$cfg" --wait 90s
else
  say "cluster $CLUSTER exists: resetting it to the start state"
fi

# 2. Images: build inventory-api from this repository; reuse images you already have instead of pulling them again.
say "build $IMAGE from app/inventory-api"
docker build -q -t "$IMAGE" app/inventory-api >/dev/null
# With Docker's containerd image store, `kind load` fails on a pulled multi-platform image ("content digest ...
# not found"): only this machine's platform is stored. Then import that one platform into the node directly.
arch="$(docker version --format '{{.Server.Arch}}')"
load_image() {
  kind load docker-image "$1" --name "$CLUSTER" >/dev/null 2>&1 && return 0
  docker save --platform "linux/$arch" "$1" \
    | docker exec -i "$CLUSTER-control-plane" ctr --namespace=k8s.io images import --snapshotter=overlayfs - >/dev/null
}
for img in "$IMAGE" alpine:3.21 prom/prometheus:v3.5.0 grafana/grafana:12.1.0; do
  if docker image inspect "$img" >/dev/null 2>&1; then load_image "$img"; fi
done

# 3. Workloads. inventory-api comes from the Helm chart in Git, exactly as the chart says (FAULT_ENABLED "false").
say "install inventory-api from platform/helm/inventory-api, the shopper, Prometheus and Grafana"
# kubectl apply downloads the API schema first; on a busy VM the first download can take longer than apply waits
# ("failed to download openapi"). Fetch it once with a long timeout so the server has it ready.
$K --request-timeout=180s get --raw /openapi/v2 >/dev/null 2>&1 || true
$K create namespace "$NS" --dry-run=client -o yaml | $K apply -f - >/dev/null
$K -n monitoring get secret grafana-admin >/dev/null 2>&1 || {
  $K create namespace monitoring --dry-run=client -o yaml | $K apply -f - >/dev/null
  $K -n monitoring create secret generic grafana-admin --from-literal=password="$(openssl rand -hex 16)" >/dev/null
}
$K apply -f labs/m3/cluster/monitoring.yaml >/dev/null
$K apply -f labs/m3/cluster/claude-readonly.yaml >/dev/null
# A reset reinstalls the release: a plain upgrade would keep the hand-made change (Helm merges with the live object).
helm uninstall inventory-api --kube-context "$CTX" -n "$NS" --wait >/dev/null 2>&1 || true
helm upgrade --install inventory-api platform/helm/inventory-api --kube-context "$CTX" -n "$NS" \
  --set image.repository=northstar/inventory-api --set image.tag=m3 --wait --timeout 3m >/dev/null
$K apply -f labs/m3/cluster/shopper.yaml >/dev/null
for d in "$NS/inventory-api" "$NS/shopper" monitoring/prometheus monitoring/grafana; do
  $K -n "${d%/*}" rollout status "deployment/${d#*/}" --timeout 180s >/dev/null
done

# 4. Credentials for Claude, written to files and never printed.
say "write read-only credentials to $SECRETS/"
mkdir -p "$SECRETS"; chmod 700 "$SECRETS"
umask 077
kind get kubeconfig --name "$CLUSTER" > "$SECRETS/admin.kubeconfig"
server="$($K config view --raw --minify -o jsonpath='{.clusters[0].cluster.server}')"
ca="$($K config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
token="$($K -n "$NS" create token claude-readonly --duration 24h)"
cat > "$SECRETS/claude-readonly.kubeconfig" <<KCFG
apiVersion: v1
kind: Config
clusters:
  - name: $CLUSTER
    cluster: {server: "$server", certificate-authority-data: "$ca"}
users:
  - name: claude-readonly
    user: {token: "$token"}
contexts:
  - name: claude-readonly
    context: {cluster: $CLUSTER, user: claude-readonly, namespace: $NS}
current-context: claude-readonly
KCFG
# The same identity for Step 3, where Claude calls the Kubernetes API with curl: the bearer token and the cluster's CA.
printf '%s\n' "$token" > "$SECRETS/claude-readonly.token"
printf '%s' "$ca" | base64 -d > "$SECRETS/cluster-ca.crt"
unset token

gpass="$($K -n monitoring get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d)"
g="http://localhost:$GRAFANA_PORT"
for _ in $(seq 1 60); do curl -sf "$g/api/health" >/dev/null && break; sleep 2; done
said="$(curl -sf -u "admin:$gpass" "$g/api/serviceaccounts/search?query=claude-viewer" | jq -r '.serviceAccounts[0].id // empty')"
if [ -z "$said" ]; then
  said="$(curl -sf -u "admin:$gpass" -H 'Content-Type: application/json' -X POST "$g/api/serviceaccounts" \
    -d '{"name":"claude-viewer","role":"Viewer"}' | jq -r .id)"
fi
curl -sf -u "admin:$gpass" -H 'Content-Type: application/json' -X POST "$g/api/serviceaccounts/$said/tokens" \
  -d "{\"name\":\"m3-$(date +%s)\",\"secondsToLive\":86400}" | jq -r .key > "$SECRETS/grafana-viewer.token"
unset gpass
[ -s "$SECRETS/grafana-viewer.token" ] || { echo "could not create the Grafana viewer token" >&2; exit 1; }

# 5. A healthy baseline, then the incident: someone changes the live Deployment by hand, outside Git and Helm.
say "healthy traffic for ${BASELINE_SECONDS}s, so Prometheus has a baseline"
sleep "$BASELINE_SECONDS"
$K -n "$NS" set env deployment/inventory-api FAULT_ENABLED=true FAULT_ERROR_RATE=0.3 >/dev/null
$K -n "$NS" annotate deployment/inventory-api kubernetes.io/change-cause="tune inventory timeouts (hotfix)" --overwrite >/dev/null
$K -n "$NS" rollout status deployment/inventory-api --timeout 120s >/dev/null
started="$(date -u +%H:%M)"

echo "ready: cluster $CLUSTER, namespace $NS"
echo "  Prometheus  http://localhost:$PROMETHEUS_PORT"
echo "  Grafana     http://localhost:$GRAFANA_PORT  (Viewer token in $SECRETS/grafana-viewer.token)"
echo "  kubeconfigs $SECRETS/claude-readonly.kubeconfig (read-only), $SECRETS/admin.kubeconfig (admin: for you, not Claude)"
echo "  API token   $SECRETS/claude-readonly.token (read-only), CA $SECRETS/cluster-ca.crt"
echo "something changed in the cluster at about $started UTC; the shop's catalogue has been failing since"
