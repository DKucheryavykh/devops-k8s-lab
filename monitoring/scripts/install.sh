#!/usr/bin/env bash
# Run from the repository root on the Stage 3 cluster.
set -euo pipefail
: "${KUBECONFIG:?Set one private kubeconfig}"
[[ "$KUBECONFIG" != *:* ]]
export LAB_CLUSTER=devops-lab-v2
ctx=kind-$LAB_CLUSTER
k(){ timeout 180 kubectl --context "$ctx" "$@"; }
[[ $(k get nodes -o name | sort) == "$(printf 'node/devops-lab-v2-%s\n' control-plane worker worker2)" ]]
timeout 1800 python3 monitoring/scripts/preload.py
k apply -f kubernetes/edge.yaml
k rollout status -n lab-edge deployment/traefik --timeout=150s
bash monitoring/scripts/stack.sh
for attempt in {1..20}; do
  if python3 monitoring/scripts/check.py status; then exit 0; fi
  sleep 10
done
echo "Targets or rule evaluation failed to converge" >&2
exit 1
