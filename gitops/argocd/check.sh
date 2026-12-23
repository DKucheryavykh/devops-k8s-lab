#!/usr/bin/env bash
# No writes to application resources. No credentials printed or stored.
set -euo pipefail
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
cd "$(dirname "$0")"
ctx=kind-devops-lab-v2
k(){ timeout 60 kubectl --context "$ctx" "$@"; }
a(){ k -n argocd "$@"; }
for d in deployment/argocd-server deployment/argocd-repo-server deployment/argocd-redis statefulset/argocd-application-controller; do
  a rollout status "$d" --timeout=45s
done
python3 registration.py check
python3 verify.py "${1:-adopted}"
a get svc -o json | python3 -c '
import json,sys
ss=json.load(sys.stdin)["items"]
if not ss or any(s["spec"]["type"]!="ClusterIP" or s["spec"].get("externalIPs") for s in ss):
    sys.exit("Unexpected Service exposure")
print("Services internal:",len(ss))'
tmp=$(mktemp -d)
a get secret argocd-secret -o 'jsonpath={.data.tls\.crt}' | base64 -d > "$tmp/ca.crt"
kubectl --context "$ctx" -n argocd port-forward --address=127.0.0.1 svc/argocd-server :443 >"$tmp/forward" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -rf "$tmp"' EXIT
for i in {1..60}; do
  if grep -q 'Forwarding from' "$tmp/forward"; then break; fi
  sleep 0.2
done
port=$(sed -n 's/^Forwarding from 127.0.0.1:\([0-9]*\) .*/\1/p' "$tmp/forward")
[[ $port =~ ^[0-9]+$ ]]
get(){ curl --noproxy '*' --max-time 12 --resolve "localhost:$port:127.0.0.1" --cacert "$tmp/ca.crt" -sS "https://localhost:$port/$1" -o "$tmp/result" -w '%{http_code}'; }
for path in '' healthz api/version api/v1/applications; do
  code=$(get "$path")
  echo "/$path $code"
  case "$path" in
    '') [[ $code == 200 ]]; grep -qi '<title>Argo CD</title>' "$tmp/result" ;;
    api/version) [[ $code == 200 ]]; grep -q 'v3\.6\.6' "$tmp/result" ;;
    healthz) [[ $code == 200 ]] ;;
    api/v1/applications) [[ $code == 401 || $code == 403 ]] ;;
  esac
done
# Optional only: a temporary checkout inside repo-server, never a sync.
[[ ${2:-} == --network ]] || exit 0
source_fields=$(python3 -c 'import yaml
s=yaml.safe_load(open("../devops-v2/application.yaml"))["spec"]["source"]
print(s["targetRevision"],s["helm"]["valuesObject"]["image"]["digest"],s["helm"]["valuesObject"].get("ownership","combined"))')
read -r revision digest ownership <<< "$source_fields"
[[ $revision =~ ^[0-9a-f]{40}$ && $digest =~ ^sha256:[0-9a-f]{64}$ ]]
a exec deploy/argocd-repo-server -c repo-server -- sh -ec '
  dir=$(mktemp -d)
  trap "rm -rf -- $dir" EXIT
  printf "GET /v2/ HTTP/1.1\r\nHost: ghcr.io\r\nConnection: close\r\n\r\n" |
    openssl s_client -quiet -connect ghcr.io:443 -servername ghcr.io -verify_hostname ghcr.io -verify_return_error > "$dir/response" 2>/dev/null
  head -1 "$dir/response" | grep " 401 "
  cd "$dir"
  git init -q
  git fetch -q --depth 1 https://github.com/DKucheryavykh/devops-k8s-lab.git "$2"
  git checkout -q --detach FETCH_HEAD
  test "$(git rev-parse HEAD)" = "$2"
  helm version --short
  expected=8
  if [ "$3" = application ]; then expected=5; fi
  helm template devops-demo helm/devops-demo -n devops-v2 --set ownership="$3" --set image.pullPolicy=IfNotPresent \
    --set-string image.repository=ghcr.io/dkucheryavykh/devops-k8s-lab --set-string image.digest="$1" > "$dir/render"
  grep "^kind: " "$dir/render"
  test "$(grep -c "^kind: " "$dir/render")" = "$expected"
  grep -F "ghcr.io/dkucheryavykh/devops-k8s-lab@$1" "$dir/render"
' sh "$digest" "$revision" "$ownership"
