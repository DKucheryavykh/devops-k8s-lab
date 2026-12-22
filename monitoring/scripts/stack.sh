#!/usr/bin/env bash
set -euo pipefail
: "${KUBECONFIG:?Use a dedicated v2 kubeconfig}"
[[ $KUBECONFIG != *:* ]]
umask 077
ctx=kind-devops-lab-v2
k(){ timeout 90 kubectl --context "$ctx" "$@"; }
[[ $(k get nodes -o name | sort) == "$(printf 'node/devops-lab-v2-%s\n' control-plane worker worker2)" ]]
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
version=96.9.1
curl -fsSL --proxy "${LAB_PROXY:-}" --max-time 120 --retry 2 \
 "https://github.com/prometheus-community/helm-charts/releases/download/kube-prometheus-stack-$version/kube-prometheus-stack-$version.tgz" -o "$d/kps.tgz"
echo "509b1c02ad48cb91a69e0bb7eaf2548d02fb356e50174e30bb34f7e4d5d8eafe  $d/kps.tgz" | sha256sum -c -
k create ns monitoring --dry-run=client -o yaml | k apply -f -
secret=$(k -n monitoring get secret lab-grafana-admin --ignore-not-found -oname)
if [[ -z $secret ]]; then
  openssl rand -hex 32 | tr -d '\n' >"$d/password"
  k -n monitoring create secret generic lab-grafana-admin \
    --from-literal=admin-user=admin --from-file=admin-password="$d/password"
fi
k -n monitoring create configmap lab-dashboards --from-file=monitoring/dashboards --dry-run=client -oyaml | k apply -f -
timeout 480 helm upgrade --install monitoring "$d/kps.tgz" --kube-context "$ctx" \
  -n monitoring -f monitoring/values.yaml --timeout 7m --wait >"$d/result"
grep -E '^(NAME|STATUS|REVISION):' "$d/result"
k apply -f monitoring/servicemonitor.yaml -f monitoring/edge.yaml
k apply -f monitoring/receiver.yaml -f monitoring/loki.yaml -f monitoring/alloy.yaml
for component in lab-receiver loki alloy; do
  timeout 165 kubectl --context "$ctx" -n monitoring rollout status deployment/"$component" --timeout=150s
done
k apply -f monitoring/alerts.yaml
