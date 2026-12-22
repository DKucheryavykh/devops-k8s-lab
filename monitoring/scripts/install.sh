#!/usr/bin/env bash
# Run from the repository root on the Stage 3 cluster.
set -euo pipefail
: "${KUBECONFIG:?Set one private kubeconfig}"
[[ "$KUBECONFIG" != *:* ]]
export LAB_CLUSTER=devops-lab-v2
ctx=kind-$LAB_CLUSTER
k(){ timeout 180 kubectl --context "$ctx" "$@"; }
[[ $(k get nodes -o name | sort) == "$(printf 'node/devops-lab-v2-%s\n' control-plane worker worker2)" ]]
timeout 20 helm --kube-context "$ctx" status devops-demo -n devops-v2 >/dev/null
timeout 360 docker build -t devops-lab-v2-app:2.0.0-obs .
bash scripts/k8s/import.sh devops-lab-v2-app:2.0.0-obs
timeout 1800 python3 monitoring/scripts/preload.py
k apply -f kubernetes/edge.yaml
timeout 210 helm --kube-context "$ctx" upgrade devops-demo helm/devops-demo --reuse-values \
  -n devops-v2 --set-string image.tag=2.0.0-obs --wait --timeout 180s
k rollout status -n lab-edge deployment/traefik --timeout=150s
bash monitoring/scripts/stack.sh
for attempt in {1..20}; do
  if python3 monitoring/scripts/check.py status; then exit 0; fi
  sleep 10
done
echo "Targets or rule evaluation failed to converge" >&2
exit 1
