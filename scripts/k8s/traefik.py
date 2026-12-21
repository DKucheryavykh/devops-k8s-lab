"""Fetch a verified Traefik linux/amd64 OCI archive into a private build directory."""

from functools import cache
import os
import subprocess as sp
import hashlib
import json
import tarfile
import sys
from pathlib import Path

if len(sys.argv) != 2 or sys.flags.optimize:
    raise SystemExit("Specify private artifact directory, use standard Python mode")
os.chdir(sys.argv[1])


def curl(url, auth=""):
    return sp.check_output(
        [
            "curl",
            "--proxy",
            os.environ.get("LAB_PROXY", ""),
            "--max-time",
            "120",
            "--retry",
            "2",
            "-fsSL",
            "--config",
            "-",
            url,
        ],
        input=auth.encode(),
    )


@cache
def registry_token():
    return json.loads(
        curl(
            "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/traefik:pull"
        )
    )["token"]


def get(d, m=False):
    print(d, flush=True)
    p = Path("blobs", d.replace(":", "/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        data = curl(
            "https://registry-1.docker.io/v2/library/traefik/"
            + ("manifests/" if m else "blobs/")
            + d,
            'header = "Authorization: Bearer '
            + registry_token()
            + '"\nheader = "Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json"\n',
        )
        if "sha256:" + hashlib.sha256(data).hexdigest() != d:
            raise ValueError("Downloaded digest mismatch")
        p.write_bytes(data)
    if "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest() != d:
        raise ValueError("Digest mismatch")
    if m:
        return json.loads(p.read_bytes())


index = get(
    "sha256:1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09", True
)
ref = next(
    x
    for x in index["manifests"]
    if x["platform"]["os"] == "linux" and x["platform"]["architecture"] == "amd64"
)
m = get(ref["digest"], True)
for layer in [m["config"], *m["layers"]]:
    get(layer["digest"])
ref["annotations"] = {
    "io.containerd.image.name": "docker.io/library/traefik:v3.8.3",
    "org.opencontainers.image.ref.name": "v3.8.3",
}
Path("index.json").write_text(json.dumps(dict(schemaVersion=2, manifests=[ref])))
Path("oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
with tarfile.open("edge.tar.tmp", "w") as t:
    for f in ["index.json", "oci-layout"]:
        t.add(f)
    for entry in [ref, m["config"], *m["layers"]]:
        t.add(Path("blobs", entry["digest"].replace(":", "/")))
os.replace("edge.tar.tmp", "edge.tar")
