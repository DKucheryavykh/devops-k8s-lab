#!/usr/bin/env bash
set -euo pipefail
dest=${1:?provide a private tools directory}
mkdir -p "$dest"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
while read -r tool digest url; do
  curl --proto '=https' --proto-redir '=https' -fsSL --max-time 180 --retry 1 "$url" -o "$tmp/tool.tgz"
  echo "$digest  $tmp/tool.tgz" | sha256sum -c -
  case "$url" in
    *.tar.gz) tar xOzf "$tmp/tool.tgz" --wildcards --no-anchored "$tool" > "$tmp/$tool" ;;
    *) mv "$tmp/tool.tgz" "$tmp/$tool" ;;
  esac
  test -s "$tmp/$tool"
  install -m 0755 "$tmp/$tool" "$dest/$tool"
done < "${2:-scripts/ci/tools.lock}"
