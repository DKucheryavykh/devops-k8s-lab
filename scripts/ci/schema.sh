#!/usr/bin/env bash
set -euo pipefail
base=https://raw.githubusercontent.com
core=$base/yannh/kubernetes-json-schema/d1c4696e4196b30341bd6831f1eaead0585ce936
crds=$base/datreeio/CRDs-catalog/6e41066928e40c53fca051e347546547ec96bb43
timeout 150 kubeconform -strict -summary -kubernetes-version 1.37.0 \
  -schema-location "$core/v1.37.0-standalone-strict/{{.ResourceKind}}{{.KindSuffix}}.json" \
  -schema-location "$crds/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json" "$@"
