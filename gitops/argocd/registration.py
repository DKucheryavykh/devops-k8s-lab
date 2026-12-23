"""Create a credential-free registration before the first Helm install."""

import base64
import json
import subprocess
import sys
from pathlib import Path

CONTEXT = "kind-devops-lab-v2"
NAME = "devops-v2-local"
LABEL = "argocd.argoproj.io/secret-type"
TARGET = {
    "name": NAME,
    "server": "https://kubernetes.default.svc",
    "project": "devops-lab",
    "namespaces": "devops-v2",
    "clusterResources": "false",
    "config": "{}",
}


def kubectl(*args, data=None, namespace="argocd"):
    return subprocess.check_output(
        [
            "kubectl",
            "--kubeconfig",
            str(Path.home() / ".kube/devops-lab-v2.yaml"),
            "--context",
            CONTEXT,
            "-n",
            namespace,
            *args,
        ],
        input=data,
        timeout=20,
    )


def registrations():
    return json.loads(kubectl("get", "secrets", "-l", LABEL + "=cluster", "-ojson"))["items"]


def verify(items):
    if len(items) != 1:
        raise SystemExit("Expected exactly one scoped registration")
    obj = items[0]
    values = {k: base64.b64decode(v, validate=True) for k, v in obj["data"].items()}
    if (
        obj["metadata"]["name"] != NAME
        or obj["metadata"].get("deletionTimestamp")
        or obj["metadata"]["labels"].get(LABEL) != "cluster"
        or values != {k: v.encode() for k, v in TARGET.items()}
    ):
        raise SystemExit("Unexpected registration or credentials")


def prepare():
    items = registrations()
    if not items:
        if kubectl("get", "cm", "argocd-cm", "--ignore-not-found", "-o", "name").strip():
            raise SystemExit("Existing Foundation without scoped registration")
        obj = {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "metadata": {"name": NAME, "namespace": "argocd", "labels": {LABEL: "cluster"}},
            "stringData": TARGET,
        }
        kubectl("create", "-f", "-", data=json.dumps(obj).encode())
        items = registrations()
    verify(items)


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["check"]:
        verify(registrations())
    else:
        raise SystemExit("Expected prepare or check")
