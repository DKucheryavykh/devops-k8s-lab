"""Import a local unsigned fixture differing from A only by a manifest annotation."""

import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path

import yaml

NODE = "devops-lab-policy-test-control-plane"
IMAGE = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "gitops/devops-v2/application.yaml").read_text()
)["spec"]["source"]["helm"]["valuesObject"]["image"]
CTR = ["docker", "exec", "-i", NODE, "ctr", "-n", "k8s.io"]


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def read(key):
    data = (
        subprocess.check_output([*CTR, "content", "get", key], timeout=20)
        if key == IMAGE["digest"]
        else subprocess.check_output(
            ["regctl", "blob", "get", IMAGE["repository"], key], timeout=90
        )
    )
    if digest(data) != key:
        raise ValueError("content mismatch")
    return data


def build():
    cluster = subprocess.check_output(
        ["docker", "inspect", "-f", '{{index .Config.Labels "io.x-k8s.kind.cluster"}}', NODE],
        text=True,
        timeout=8,
    ).strip()
    if cluster != "devops-lab-policy-test":
        raise SystemExit("Wrong fixture cluster")
    m = json.loads(read(IMAGE["digest"]))
    m.setdefault("annotations", {})["lab.dev/fixture"] = "unsigned-b2"
    data = json.dumps(m, sort_keys=True, separators=(",", ":")).encode()
    key = digest(data)
    desc = dict(
        mediaType=m["mediaType"],
        digest=key,
        size=len(data),
        annotations={"org.opencontainers.image.ref.name": "fixture-b2"},
    )
    with tempfile.TemporaryFile() as f:
        with tarfile.open(fileobj=f, mode="w") as tar:

            def add(name, b):
                info = tarfile.TarInfo(name)
                info.size = len(b)
                tar.addfile(info, io.BytesIO(b))

            add("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
            add("index.json", json.dumps(dict(schemaVersion=2, manifests=[desc])).encode())
            for blob in [m["config"], *m["layers"]]:
                d = blob["digest"]
                add("blobs/" + d.replace(":", "/"), read(d))
            add("blobs/" + key.replace(":", "/"), data)
        f.seek(0)
        subprocess.run(
            [
                *CTR,
                "images",
                "import",
                "--local",
                "--digests",
                "--base-name",
                IMAGE["repository"],
                "-",
            ],
            stdin=f,
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=60,
        )
    print(key)


if __name__ == "__main__":
    build()
