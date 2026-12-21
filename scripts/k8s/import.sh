#!/usr/bin/env bash
set -euo pipefail
n=${LAB_CLUSTER-devops-lab-v2}
[[ "$n" == devops-lab-v2 || "$n" == devops-lab-v2-acceptance ]] || exit 1
(( $# > 0 )) || { echo "Specify an image to import" >&2; exit 1; }
for image in "$@"; do
  for suffix in control-plane worker worker2; do
    node=$n-$suffix
    test "$(timeout 15 docker inspect -f '{{index .Config.Labels "io.x-k8s.kind.cluster"}}' "$node")" = "$n"
    timeout 90 docker save --platform linux/amd64 "$image" |
      timeout 100 docker exec -i "$node" ctr -n k8s.io images import --platform linux/amd64 -
  done
done
