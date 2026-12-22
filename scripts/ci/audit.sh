#!/usr/bin/env bash
set -euo pipefail
out=${1:?report directory}
mkdir -p "$out"
# pip-audit --disable-pip does not follow nested -r consistently.
status=0
for lock in app/requirements.txt requirements-dev.txt requirements-ci.txt scripts/ci/audit.txt; do
  report="$out/$(basename "$lock" .txt).json"
  timeout 150 pip-audit --strict --disable-pip --require-hashes -r "$lock" -f json -o "$report" || status=1
  python - "$lock" "$report" <<'PY' || status=1
import json, re, sys
from pathlib import Path
def key(name):
    return re.sub('[-_.]+', '-', name.lower())
expected = {(key(n),v) for n,v in re.findall(r'^([\w.-]+)==([^\s]+)',Path(sys.argv[1]).read_text(),re.M)}
rows = json.loads(Path(sys.argv[2]).read_text())['dependencies']
if not expected or expected != {(key(r['name']),r['version']) for r in rows}:
    sys.exit("Incomplete pip-audit report")
print(sys.argv[1], len(rows), 'checked')
for row in rows:
    for v in row['vulns']:
        print(row['name'],v['id'],v['fix_versions'])
if any(r['vulns'] for r in rows):
    sys.exit(1)
PY
done
exit "$status"
