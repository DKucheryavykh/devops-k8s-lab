#!/usr/bin/env bash
# No writes to application resources. No credentials printed or stored.
set -euo pipefail
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
k(){ timeout 60 kubectl --context "$ctx" "$@"; }
a(){ k -n argocd "$@"; }
for d in deployment/argocd-server deployment/argocd-repo-server deployment/argocd-redis statefulset/argocd-application-controller; do
  a rollout status "$d" --timeout=45s
done
objects=$(a get applications.argoproj.io,applicationsets.argoproj.io -o name)
[[ -z $objects ]]
a get svc -o json | python3 -c '
import json,sys
ss=json.load(sys.stdin)["items"]
if not ss or any(s["spec"]["type"]!="ClusterIP" or s["spec"].get("externalIPs") for s in ss):
    sys.exit("Unexpected Service exposure")
print("Services internal:",len(ss))'
for sa in argocd-application-controller argocd-server argocd-repo-server; do
  for op in "patch deployments.apps" "get secrets"; do
    read -r verb resource <<<"$op"
    if reply=$(k auth can-i "$verb" "$resource" -n devops-v2 --as="system:serviceaccount:argocd:$sa"); then
      echo "Unexpected access: $sa $op"; exit 1
    fi
    [[ $reply == no ]]
    echo "$sa $op devops-v2 denied"
  done
done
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
digest=sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc
a exec deploy/argocd-repo-server -c repo-server -- sh -ec '
  dir=$(mktemp -d)
  trap "rm -rf -- $dir" EXIT
  printf "GET /v2/ HTTP/1.1\r\nHost: ghcr.io\r\nConnection: close\r\n\r\n" |
    openssl s_client -quiet -connect ghcr.io:443 -servername ghcr.io -verify_hostname ghcr.io -verify_return_error > "$dir/response" 2>/dev/null
  head -1 "$dir/response" | grep " 401 "
  git clone --quiet --depth 1 --branch main https://github.com/DKucheryavykh/devops-k8s-lab.git "$dir/src"
  cd "$dir/src"
  git rev-parse HEAD
  helm version --short
  helm template devops-demo helm/devops-demo -n devops-v2 --set image.pullPolicy=IfNotPresent \
    --set-string image.repository=ghcr.io/dkucheryavykh/devops-k8s-lab --set-string image.digest="$1" > "$dir/render"
  grep "^kind: " "$dir/render"
  test "$(grep -c "^kind: " "$dir/render")" = 8
  grep -F "ghcr.io/dkucheryavykh/devops-k8s-lab@$1" "$dir/render"
' sh "$digest"
