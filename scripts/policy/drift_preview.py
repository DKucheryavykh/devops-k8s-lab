"""Server dry-run only. Never submit a persistent drift or a sync."""

import json
import os
import subprocess
from pathlib import Path

from scripts.policy.split import render


def main():
    expected = Path.home() / ".kube/devops-lab-v2.yaml"
    if os.environ.get("KUBECONFIG") != str(expected):
        raise SystemExit("Use the dedicated devops-lab-v2 kubeconfig")

    def request(*args):
        return json.loads(
            subprocess.check_output(
                [
                    "kubectl",
                    "--context",
                    "kind-devops-lab-v2",
                    "-n",
                    "devops-v2",
                    *args,
                    "-ojson",
                    "--warnings-as-errors",
                ],
                timeout=15,
            )
        )

    name = "devops-demo-config"
    target = "configmap/" + name
    desired = render("application")["ConfigMap", name]["data"]
    before = request("get", target)
    if before["data"] != desired:
        raise SystemExit("Existing drift, abort")
    value = "gitops-drift-preview"
    if value == desired["APP_MESSAGE"]:
        raise SystemExit("No change to preview")
    ops = [
        dict(
            op="test", path="/metadata/resourceVersion", value=before["metadata"]["resourceVersion"]
        ),
        dict(op="test", path="/data", value=desired),
        dict(op="replace", path="/data/APP_MESSAGE", value=value),
    ]
    preview = request("patch", target, "--type=json", "--dry-run=server", "-p", json.dumps(ops))
    after = request("get", target)
    if preview["data"] != dict(desired, APP_MESSAGE=value) or before != after:
        raise SystemExit("Unexpected dry-run or concurrent update")
    print("APP_MESSAGE dry-run accepted, live object unchanged")


if __name__ == "__main__":
    main()
