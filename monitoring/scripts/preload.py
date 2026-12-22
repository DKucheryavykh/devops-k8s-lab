"""Load pinned linux/amd64 images directly into v2 containerd. No daemon changes."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile


def curl(url, bearer="", span=None):
    headers = 'header = "Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json"\n'
    if bearer:
        headers += 'header = "Authorization: Bearer ' + bearer + '"\n'
    args = [
        "curl",
        "--proxy",
        os.getenv("LAB_PROXY", ""),
        "-fsSL",
        "--max-time",
        "300",
        "--retry",
        "2",
        "--config",
        "-",
    ]
    if span:
        args += ["--range", span]
    return subprocess.check_output(args + [url], input=headers.encode(), timeout=930)


def load(line):
    image, pin = line.split()
    registry, repo = image.split("/", 1)
    repo, tag = repo.split(":")
    host = "registry-1.docker.io" if registry == "docker.io" else registry

    def token():
        if registry == "docker.io":
            url = "https://auth.docker.io/token?service=registry.docker.io"
        elif registry == "ghcr.io":
            url = "https://ghcr.io/token?service=ghcr.io"
        else:
            return ""
        return json.loads(curl(url + "&scope=repository:" + repo + ":pull"))["token"]

    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)

        def get(digest, size=0, kind="manifests"):
            url = f"https://{host}/v2/{repo}/{kind}/{digest}"
            auth = token()
            if size > 100_000_000 and registry == "docker.io":
                step = 8_000_000

                def chunk(start):
                    last = min(start + step, size) - 1
                    block = curl(url, auth, f"{start}-{last}")
                    if len(block) != last - start + 1:
                        raise ValueError("Bad range length")
                    return block

                with ThreadPoolExecutor(4) as pool:
                    data = b"".join(pool.map(chunk, range(0, size, step)))
            else:
                data = curl(url, auth)
            if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Digest mismatch: " + image)
            dest = work / "blobs" / digest.replace(":", "/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return data

        raw = get(pin)
        manifest = json.loads(raw)
        if "manifests" in manifest:
            ref = next(
                x
                for x in manifest["manifests"]
                if x.get("platform", {}).get("os") == "linux"
                and x["platform"]["architecture"] == "amd64"
            )
            manifest = json.loads(get(ref["digest"]))
        else:
            ref = dict(digest=pin, size=len(raw), mediaType=manifest["mediaType"])
        for layer in [manifest["config"], *manifest["layers"]]:
            get(layer["digest"], layer["size"], "blobs")
        ref["annotations"] = {
            "io.containerd.image.name": image,
            "org.opencontainers.image.ref.name": tag,
        }
        (work / "index.json").write_text(
            json.dumps(dict(schemaVersion=2, manifests=[ref]))
        )
        (work / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
        with tarfile.open(work / "image.tar", "w") as archive:
            for f in ["index.json", "oci-layout", "blobs"]:
                archive.add(work / f, f)
        nodes = ["worker", "worker2"] + (
            ["control-plane"] if "node-exporter" in image else []
        )
        for node in nodes:
            with open(work / "image.tar", "rb") as src:
                subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        "devops-lab-v2-" + node,
                        "ctr",
                        "-n",
                        "k8s.io",
                        "images",
                        "import",
                        "-",
                    ],
                    stdin=src,
                    stdout=subprocess.DEVNULL,
                    timeout=200,
                    check=True,
                )
        print("Imported", image, flush=True)


if __name__ == "__main__":
    images = (
        (Path(__file__).resolve().parents[1] / "images.lock").read_text().splitlines()
    )
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(load, images))
