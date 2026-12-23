#!/usr/bin/env bash
set -euo pipefail
bundle=${1:?OCI archive}
work=${2:?empty workspace}
mkdir -p "$work/layout"
tar xf "$bundle" -C "$work/layout"
ids=$(python scripts/ci/oci.py "$work/layout")
read -r digest config <<<"$ids"
docker load -i "$bundle"
image=$digest
if ! docker image inspect "$image" >/dev/null 2>&1; then image=$config; fi
test "$(docker image inspect -f '{{.Id}}' "$image")" = "$image"
id=$(docker run -d --pull=never --read-only --tmpfs /tmp:rw,nosuid,nodev,noexec,size=32m \
  --cap-drop ALL --security-opt no-new-privileges --publish 127.0.0.1::8080 "$image")
trap 'docker stop -t 35 "$id" >/dev/null; docker rm "$id" >/dev/null' EXIT
test "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}} {{.Image}}' "$id")" = "true $image"
docker exec "$id" python -c '
import os,sys
s=dict(row.split(":",1) for row in open("/proc/1/status"))
for key in ("CapEff","CapPrm","CapBnd","CapAmb"):
    if int(s[key],16): sys.exit(key)
if os.getuid()!=10001 or os.getgid()!=10001 or int(s["NoNewPrivs"])!=1 or not os.statvfs("/").f_flag & os.ST_RDONLY:
    sys.exit("Unexpected security context")
print("uid/gid 10001, root ro, capabilities zero, NoNewPrivs=1")'
url=http://$(docker port "$id" 8080/tcp)
for path in /health /ready / /metrics; do
  code=$(curl --noproxy '*' --silent --show-error --max-time 4 --retry 8 --retry-all-errors \
    --retry-delay 1 --retry-max-time 20 -w '%{http_code}' -o "$work/http" "$url$path")
  echo "$path $code"
  test "$code" = 200
  if [[ $path == / ]]; then
    python -c 'import json, sys
body = json.load(sys.stdin)
if body.get("service") != "devops-k8s-lab" or body.get("release") != "B":
    sys.exit("Unexpected application release")' < "$work/http"
  fi
done
grep -q '^app_requests_total{' "$work/http"
echo "$digest" > "$work/digest"
