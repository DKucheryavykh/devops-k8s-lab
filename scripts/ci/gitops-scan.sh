#!/usr/bin/env bash
# Run from the repository root after scripts/ci/tools.sh BIN scripts/ci/security.lock. Default gate scans the checkout.
set -euo pipefail
umask 077
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
chart=${1:-"$d/chart.tgz"}
if [[ ! -f $chart ]]; then
  curl -fsSL --max-time 60 https://github.com/argoproj/argo-helm/releases/download/argo-cd-10.20.12/argo-cd-10.20.12.tgz -o "$chart"
fi
echo "f97db3ace770f5e137a21fe0faaa4b5b849276991c4062c1e88ace8b6c147d22  $chart" | sha256sum -c -
cp -R gitops "$d/tree"
[[ $# -le 1 ]] || exit 2
helm template argocd "$chart" -n argocd -f gitops/argocd/values.yaml \
  --post-renderer "$PWD/gitops/argocd/post-render" > "$d/tree/foundation.yaml"
python3 - "$d/tree" <<'PY'
import sys, yaml
from pathlib import Path
from scripts.policy.split import verify, render
verify()
root = Path(sys.argv[1])
docs = [x for x in yaml.safe_load_all((root/'foundation.yaml').read_text()) if x]
if len(docs) != 32 or any(x['kind']=='Secret' and (x.get('data') or x.get('stringData')) for x in docs):
    sys.exit('Unexpected Foundation inventory or secret payload')
for mode in ('platform','application'):
    (root/f'{mode}.yaml').write_text(yaml.safe_dump_all(render(mode).values()))
PY
timeout 150 trivy config --ignorefile "" --format json -o "$d/gitops.json" "$d/tree"
python3 - "$d" <<'PY'
import json, sys
from pathlib import Path
d=Path(sys.argv[1])
root=d/'tree'
required={str(x.relative_to(root)) for x in root.rglob('*') if x.suffix in ('.yaml','.yml','.json')} - {'argocd/values.yaml'}
results=json.loads((d/'gitops.json').read_text())['Results']
covered={x['Target'] for x in results if x.get('Class')=='config' and x.get('MisconfSummary')}
print('Coverage',len(required & covered),'/',len(required))
if required-covered:
    sys.exit('Missing targets '+str(sorted(required-covered)))
for x in results:
    for m in x.get('Misconfigurations',[]):
        print(x['Target'],m['ID'],m['Severity'])
PY
python3 scripts/ci/policy.py "$d/gitops.json"
