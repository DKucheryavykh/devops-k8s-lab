#!/usr/bin/env bash
# Fresh, dedicated cluster only. Run from the repository root.
set -euo pipefail
: "${KUBECONFIG:?export a new private kubeconfig path}"
if [[ -e "$KUBECONFIG" || -L "$KUBECONFIG" || "$KUBECONFIG" == *:* ]]; then
  echo "Use one new kubeconfig path" >&2
  exit 1
fi
umask 077
n=${LAB_CLUSTER-devops-lab-v2}
case "$n" in
  devops-lab-v2) port=18081; tag=2.0.0-local ;;
  devops-lab-v2-acceptance) port=18082; tag=2.0.0-acceptance ;;
  *) echo "Unsupported lab cluster" >&2; exit 1 ;;
esac
clusters=$(timeout 15 kind get clusters)
if grep -qx "$n" <<< "$clusters"; then echo "Cluster already exists"; exit 1; fi
python3 -c 'import socket, sys, yaml, cryptography; socket.socket().bind(("127.0.0.1",int(sys.argv[1])))' "$port"
d=$(mktemp -d)
echo "Artifacts $d"
sed "s/hostPort: 18081/hostPort: $port/" kind-config.yaml >"$d/kind.yaml"
fetch() {
  curl --proxy "${LAB_PROXY:-}" -fsSL --retry 2 --max-time 100 "$2" -o "$d/$1.yaml"
}
fetch cni https://raw.githubusercontent.com/aojea/kindnet/v1.8.5/install-kindnet.yaml
fetch gateway https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.7.1/standard-install.yaml
fetch ms https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.2/components.yaml
(cd "$d"; sha256sum -c -) <scripts/k8s/checksums
node=kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5
# A verified single-platform cache avoids a second multi-GB node pull.
if [[ -n ${LAB_NODE_CACHE:-} ]]; then
  [[ $(timeout 15 docker image inspect "$LAB_NODE_CACHE" --format '{{.Id}}') == sha256:1aac8018c42eb5d48fae5be507caaee789fc6d9b9b3f560359dd4157ac00d4f6 ]] || {
    echo "Unexpected cached node image" >&2; exit 1;
  }
  node=$LAB_NODE_CACHE
fi
app=devops-lab-v2-app:$tag
timeout 360 docker build -t "$app" .
timeout 300 kind create cluster --name "$n" --image "$node" --config "$d/kind.yaml" --kubeconfig "$KUBECONFIG" --retain
k(){ timeout 150 kubectl --context "kind-$n" "$@"; }
# Fresh clusters only. Absence of an API response must never authorize install.
existing=$(k get ns devops-v2 argocd --ignore-not-found -o name)
[[ -z $existing ]] || { echo "Existing lab ownership" >&2; exit 1; }
while read -r image digest; do
  if timeout 15 docker image inspect "$image" >/dev/null 2>&1; then
    echo "Checking cached $image"
  elif [[ "$image" == traefik:v3.8.3 && -n ${LAB_PROXY:-} ]] || ! timeout 300 docker pull "$image"; then
    [[ "$image" == traefik:v3.8.3 ]] || exit 1
    timeout 480 python3 scripts/k8s/traefik.py "$d"
    for suffix in control-plane worker worker2; do
      timeout 100 docker exec -i "$n-$suffix" ctr -n k8s.io images import - <"$d/edge.tar"
    done
    continue
  fi
  docker image inspect "$image" --format '{{json .RepoDigests}}' | grep -F "@sha256:$digest"
  bash scripts/k8s/import.sh "$image"
done <<'IMAGES'
ghcr.io/aojea/kindnetd:v1.8.5 7d0bfbaaae38ce21128e5791307ed9db82f8305ea5ed9e1080ddca3b1851858e
traefik:v3.8.3 1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09
registry.k8s.io/metrics-server/metrics-server:v0.9.2 4d9d1c00911c693b5c17f5306c76955822a9c4b822ae6e8d37ff6829b5eadbd1
IMAGES
bash scripts/k8s/import.sh "$app"
python3 scripts/k8s/metrics.py
sed -e 's/kindnetd:stable/kindnetd:v1.8.5/g' -e 's/dns-caching=true/dns-caching=false/' \
    -e 's/nat64=true/nat64=false/' -e 's/fastpath-threshold=20/fastpath-threshold=0/' "$d/cni.yaml" | k apply -f -
k wait --for=condition=Ready node --all --timeout=120s
k apply --server-side -f "$d/gateway.yaml"
k wait --for=condition=Established crd/httproutes.gateway.networking.k8s.io
k apply -f kubernetes/namespace.yaml
python3 scripts/k8s/metrics.py "$d/ms.yaml"
k apply -f kubernetes/edge.yaml -f kubernetes/rbac.yaml
helm template devops-demo helm/devops-demo --set-string image.tag="$tag" -n devops-v2 | k apply --dry-run=server -n devops-v2 -f -
crd=$(k get crd applications.argoproj.io --ignore-not-found -o name)
[[ -z $crd ]] || { echo "Unexpected Argo CD on fresh cluster" >&2; exit 1; }
timeout 165 helm --kube-context "kind-$n" install devops-demo helm/devops-demo --set-string image.tag="$tag" -n devops-v2 --wait --timeout 150s
k wait -n devops-v2 --for=jsonpath='{.status.readyReplicas}'=3 deployment/devops-demo --timeout=120s
k rollout status -n lab-edge deployment/traefik --timeout=120s
k wait -n lab-edge --for=condition=Programmed gateway/public --timeout=120s
k wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=120s
