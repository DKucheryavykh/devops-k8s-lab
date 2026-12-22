#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
k(){ timeout 30 kubectl --context "$ctx" "$@"; }
h(){ timeout 460 helm --kube-context "$ctx" "$@"; }
nodes=$(k get nodes -o name | sort)
[[ $nodes == "$(printf 'node/devops-lab-v2-%s\n' control-plane worker worker2)" ]]
ns=$(k get ns argocd --ignore-not-found -o name)
if [[ -n $ns ]]; then
  owner=$(k get ns argocd -o jsonpath='{.metadata.labels.lab\.dev/foundation}')
  [[ $owner == argocd ]] || { echo "Foreign namespace" >&2; exit 1; }
fi
for resource in applications.argoproj.io applicationsets.argoproj.io appprojects.argoproj.io; do
  crd=$(k get crd "$resource" --ignore-not-found -o name)
  if [[ -n $crd ]]; then
    owner=$(k get "$crd" -o jsonpath='{.metadata.annotations.meta\.helm\.sh/release-name}:{.metadata.annotations.meta\.helm\.sh/release-namespace}')
    [[ $owner == argocd:argocd ]] || { echo "Foreign CRD: $resource" >&2; exit 1; }
    if [[ $resource != appprojects.argoproj.io ]]; then
      objects=$(k get "$resource" -A -o name)
      [[ -z $objects ]] || { echo 'Foundation only: existing applications detected' >&2; exit 1; }
    fi
  fi
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
version=10.20.12
chart="$tmp/argo-cd-$version.tgz"
curl -fsSL --proto '=https' --proto-redir '=https' --max-time 100 --retry 1 \
  "https://github.com/argoproj/argo-helm/releases/download/argo-cd-$version/argo-cd-$version.tgz" -o "$chart"
echo "f97db3ace770f5e137a21fe0faaa4b5b849276991c4062c1e88ace8b6c147d22  $chart" | sha256sum -c -
opts=(-n argocd -f values.yaml --post-renderer "$PWD/post-render")
h template argocd "$chart" "${opts[@]}" >/dev/null
k apply -f namespace.yaml
python3 registration.py prepare
h upgrade --install argocd "$chart" "${opts[@]}" --wait --timeout 7m --history-max 3
k apply -f projects.yaml
