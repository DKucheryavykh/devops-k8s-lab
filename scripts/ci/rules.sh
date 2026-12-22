#!/usr/bin/env bash
set -euo pipefail
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
python -c 'import sys, yaml; yaml.safe_dump(yaml.safe_load(sys.stdin)["spec"], sys.stdout)' \
  < monitoring/alerts.yaml > "$out/rules.yml"
cp tests/prometheus/alerts.test.yml "$out/"
cd "$out"
promtool check rules rules.yml
promtool test rules alerts.test.yml
