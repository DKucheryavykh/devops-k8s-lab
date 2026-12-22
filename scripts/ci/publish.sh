#!/usr/bin/env bash
set -euo pipefail
[[ $GITHUB_EVENT_NAME == push && $GITHUB_REF == refs/heads/main && $GITHUB_REPOSITORY == DKucheryavykh/devops-k8s-lab ]]
[[ $GITHUB_SHA =~ ^[a-f0-9]{40}$ && $EXPECTED =~ ^sha256:[a-f0-9]{64}$ ]]
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
regctl image import "ocidir://$tmp:checked" "$1"
test "$(regctl image digest "ocidir://$tmp:checked")" = "$EXPECTED"
# Look up exactly this tag. Only a registry manifest 404 permits creation.
if current=$(regctl image digest "$IMAGE_NAME:$GITHUB_SHA" 2>"$tmp/error"); then
  [[ $current == "$EXPECTED" ]] || { echo "SHA tag digest conflict" >&2; exit 1; }
else
  grep -E '^failed to request manifest head .*: (request failed: )?not found \[http 404\](:.*)?$' "$tmp/error" >/dev/null || {
    echo "Cannot establish whether the SHA tag exists" >&2
    exit 1
  }
  regctl image copy "ocidir://$tmp:checked" "$IMAGE_NAME:$GITHUB_SHA"
fi
test "$(regctl image digest "$IMAGE_NAME:$GITHUB_SHA")" = "$EXPECTED"
cosign sign --yes "$IMAGE_NAME@$EXPECTED"
bash scripts/ci/verify-image.sh "$EXPECTED"
