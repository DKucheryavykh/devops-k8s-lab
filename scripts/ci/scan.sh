#!/usr/bin/env bash
set -euo pipefail
layout=${1:?validated OCI layout}
out=${2:?report directory outside checkout}
mkdir -p "$out"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp Dockerfile "$tmp/"
cp -r kubernetes "$tmp/"
mkdir "$tmp/monitoring"
cp monitoring/{alerts,alloy,edge,loki,receiver,servicemonitor}.yaml "$tmp/monitoring/"
helm template devops-demo helm/devops-demo --namespace devops-v2 --kube-version 1.37.0 > "$tmp/chart.yaml"
# Fetch first. Never convert network/DB errors into a successful scan.
trivy image --no-progress --db-repository ghcr.io/aquasecurity/trivy-db:2 --download-db-only
trivy version --format json > "$out/trivy-version.json"
python - "$out/trivy-version.json" <<'PYTHON'
import datetime, json, sys
from pathlib import Path
db = json.loads(Path(sys.argv[1]).read_text())["VulnerabilityDB"]
age = datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(db["UpdatedAt"])
if not datetime.timedelta(minutes=-5) <= age <= datetime.timedelta(hours=48):
    sys.exit("Trivy DB stale or clock invalid")
PYTHON
trivy fs --ignorefile "" --skip-db-update --scanners vuln --format json -o "$out/fs.json" .
trivy image --ignorefile "" --skip-db-update --scanners vuln --format json -o "$out/image.json" --input "$layout"
trivy config --ignorefile "" --format json -o "$out/config.json" "$tmp"
trivy image --input "$layout" --format cyclonedx -o "$out/sbom.cdx.json"
python scripts/ci/oci.py "$layout" "$out/sbom.cdx.json"
python scripts/ci/policy.py "$out"/{fs,image,config}.json
