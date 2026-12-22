#!/usr/bin/env bash
set -euo pipefail
digest=${1:?expected sha256 digest}
[[ $digest =~ ^sha256:[a-f0-9]{64}$ ]]
image=ghcr.io/dkucheryavykh/devops-k8s-lab
identity=https://github.com/DKucheryavykh/devops-k8s-lab/.github/workflows/ci.yml@refs/heads/main
test "$(regctl image digest "$image@$digest")" = "$digest"
cosign verify --certificate-identity "$identity" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com "$image@$digest"
