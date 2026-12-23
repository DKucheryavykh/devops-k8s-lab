"""Dry-run by default. Explicit live test never initiates a sync."""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from scripts.policy.split import APP, render


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-self-heal", action="store_true")
    live = parser.parse_args().live_self_heal
    expected = Path.home() / ".kube/devops-lab-v2.yaml"
    if os.environ.get("KUBECONFIG") != str(expected):
        raise SystemExit("Use the dedicated devops-lab-v2 kubeconfig")

    def request(*args, ns="devops-v2"):
        return json.loads(
            subprocess.check_output(
                [
                    "kubectl",
                    "--context",
                    "kind-devops-lab-v2",
                    "-n",
                    ns,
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
    if not live:
        return

    def application():
        app = request("get", "application.argoproj.io/devops-demo", ns="argocd")
        if (
            app["spec"] != APP["spec"]
            or app["spec"]["syncPolicy"].get("automated")
            != dict(enabled=True, selfHeal=True, prune=False, allowEmpty=False)
            or app["status"].get("conditions")
        ):
            raise SystemExit("Unexpected live Application, abort")
        return app

    def stable(app):
        status = app["status"]
        return (
            not app.get("operation")
            and status["health"]["status"] == "Healthy"
            and status["sync"]["status"] == "Synced"
            and status["sync"]["revision"] == APP["spec"]["source"]["targetRevision"]
        )

    def deployment():
        dep = request("get", "deployment/devops-demo")
        return dep["metadata"]["uid"], dep["spec"]["template"]

    initial = application()
    if not stable(initial):
        raise SystemExit("Application not stable")
    original = deployment()
    start = time.monotonic()
    changed = request("patch", target, "--type=json", "-p", json.dumps(ops))
    if changed["data"] != preview["data"]:
        raise SystemExit("Unexpected write result, inspect ConfigMap")
    print("Drift confirmed, waiting for automatic reconciliation", flush=True)
    while time.monotonic() - start < 180:
        current = request("get", target)
        app = application()
        state = app["status"].get("operationState", {})
        if (
            current["metadata"]["uid"] != before["metadata"]["uid"]
            or app["metadata"]["uid"] != initial["metadata"]["uid"]
            or current["data"] not in (desired, preview["data"])
        ):
            raise SystemExit("Unexpected concurrent change")
        if state != initial["status"].get("operationState", {}):
            if not state.get("operation", {}).get("initiatedBy", {}).get("automated") or state.get(
                "phase"
            ) in ("Failed", "Error"):
                raise SystemExit("Manual or failed operation")
            if state.get("phase") == "Succeeded" and current["data"] == desired and stable(app):
                if deployment() != original:
                    raise SystemExit("Deployment changed")
                print("Automatic restoration confirmed in", round(time.monotonic() - start, 2), "s")
                return
        time.sleep(2)
    raise SystemExit("No confirmed self-heal within 180s. Inspect live state before recovery.")


if __name__ == "__main__":
    main()
