#!/usr/bin/env bash
set -euo pipefail
# No raw finding or diff is ever printed or uploaded.
if [[ $(git rev-parse --is-shallow-repository) != false ]]; then
  echo 'Full Git history required' >&2
  exit 2
fi
scan() {
  if ! gitleaks "$@" --redact=100 --no-banner >/dev/null 2>&1; then
    echo "Gitleaks $1 failed or found a secret. Inspect locally with redaction." >&2
    exit 1
  fi
}
scan git --log-opts="--all HEAD" .
scan dir "${1:-.}"
