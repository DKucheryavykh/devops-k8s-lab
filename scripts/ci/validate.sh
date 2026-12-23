#!/usr/bin/env bash
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export COVERAGE_FILE="$tmp/.coverage"
python -m pip check
ruff check app tests scripts monitoring/scripts gitops/argocd
ruff format --check app tests scripts monitoring/scripts gitops/argocd
coverage run --branch --source=app -m pytest -q
coverage report -m --precision=2 --fail-under=90 | tee "$tmp/report"
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
  sed 's/^/    /' "$tmp/report" >> "$GITHUB_STEP_SUMMARY"
fi
docker compose config --quiet
helm lint helm/devops-demo --strict
helm template devops-demo helm/devops-demo -n devops-v2 --kube-version 1.37.0 > "$tmp/chart.yaml"
test -s "$tmp/chart.yaml"
bash scripts/ci/schema.sh "$tmp/chart.yaml" gitops/argocd/{namespace,projects}.yaml gitops/devops-v2/*.yaml gitops/admission/*.yaml kubernetes/*.yaml monitoring/{alerts,alloy,edge,loki,receiver,servicemonitor}.yaml
python3 -m scripts.policy.reconcile
bash scripts/ci/gitops-scan.sh
bash scripts/ci/rules.sh
actionlint
