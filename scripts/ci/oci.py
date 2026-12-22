"""Check a single linux/amd64 OCI manifest and bind CycloneDX to its digest."""

import hashlib
import json
import re
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def blob(root, desc):
    digest = desc["digest"]
    require(re.fullmatch("sha256:[a-f0-9]{64}", digest), "Invalid digest")
    path = root / "blobs/sha256" / digest[7:]
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    require(actual == digest[7:] and path.stat().st_size == desc["size"], "Blob mismatch")
    return path


def inspect(root):
    (desc,) = json.loads((root / "index.json").read_text())["manifests"]
    require(
        desc["mediaType"] == "application/vnd.oci.image.manifest.v1+json", "Expected one OCI image"
    )
    manifest = json.loads(blob(root, desc).read_text())
    config = json.loads(blob(root, manifest["config"]).read_text())
    require((config["os"], config["architecture"]) == ("linux", "amd64"), "Wrong platform")
    require(config["config"]["User"] == "10001:10001", "Wrong image user")
    for layer in manifest["layers"]:
        blob(root, layer)
    return desc["digest"], manifest["config"]["digest"]


def bind(path, digest):
    doc = json.loads(path.read_text())
    require(doc["bomFormat"] == "CycloneDX", "Unexpected SBOM format")
    packages = doc["components"]
    deb = sum(c.get("purl", "").startswith("pkg:deb/") for c in packages)
    python = {
        (c["name"].lower().replace("_", "-"), c["version"])
        for c in packages
        if c.get("purl", "").startswith("pkg:pypi/")
    }
    expected = set(re.findall(r"^([\w.-]+)==(\S+)", Path("app/requirements.txt").read_text(), re.M))
    require(deb and expected and expected <= python, "Incomplete SBOM")
    component = doc["metadata"]["component"]
    component["name"] = "ghcr.io/dkucheryavykh/devops-k8s-lab"
    component["version"] = digest
    component["hashes"] = [{"alg": "SHA-256", "content": digest[7:]}]
    path.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"CycloneDX {digest} deb={deb} python={len(python)}")


if __name__ == "__main__":
    image, config = inspect(Path(sys.argv[1]))
    if len(sys.argv) == 3:
        bind(Path(sys.argv[2]), image)
    else:
        print(image, config)
