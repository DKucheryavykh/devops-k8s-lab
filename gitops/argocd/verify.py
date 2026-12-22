"""Verify live policy and effective access, without applying any object."""

import json
import subprocess
import sys
from pathlib import Path

import yaml
from registration import CONTEXT, kubectl

ROOT = Path(__file__).resolve().parent
APP = ROOT.parent / "devops-v2"
CONTROLLER = "argocd-application-controller"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def access(sa, verb, resource, allowed=False, ns="devops-v2"):
    r = subprocess.run(
        [
            "kubectl",
            "--context",
            CONTEXT,
            "-n",
            ns,
            "auth",
            "can-i",
            verb,
            resource,
            "--as=system:serviceaccount:argocd:" + sa,
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    expected = (0, "yes") if allowed else (1, "no")
    require(
        (r.returncode, r.stdout.strip()) == expected,
        f"Unexpected access or API failure: {sa} {verb} {resource} {ns}",
    )


def verify(mode):
    require(mode in ("adopted", "empty"), "Expected adopted or empty")
    adopted = mode == "adopted"
    cm = json.loads(kubectl("get", "cm", "argocd-cm", "-ojson"))["data"]
    for key, val in {
        "cluster.inClusterEnabled": "true",
        "resource.respectRBAC": "strict",
        "application.resourceTrackingMethod": "annotation",
    }.items():
        require(cm.get(key) == val, f"Unexpected {key}")
    for project in yaml.safe_load_all((ROOT / "projects.yaml").read_text()):
        actual = json.loads(kubectl("get", "appproject", project["metadata"]["name"], "-ojson"))[
            "spec"
        ]
        for key, value in project["spec"].items():
            require(actual.get(key, []) == value, f"Project mismatch: {key}")
    require(
        not kubectl("get", "applicationsets.argoproj.io", "-oname").strip(),
        "Unexpected ApplicationSet",
    )
    apps = json.loads(kubectl("get", "applications.argoproj.io", "-ojson"))["items"]
    require(len(apps) == int(adopted), "Unexpected Application count")
    if adopted:
        app = apps[0]
        desired = yaml.safe_load((APP / "application.yaml").read_text())
        require(
            app["metadata"]["name"] == "devops-demo" and app["spec"] == desired["spec"],
            "Unexpected Application spec",
        )
        status = app["status"]
        require(
            not status.get("conditions")
            and not app.get("operation")
            and status["health"]["status"] == "Healthy"
            and status["sync"]["status"] == "Synced"
            and status["sync"]["revision"] == desired["spec"]["source"]["targetRevision"],
            "Application not stable",
        )
        resources = status["resources"]
        require(
            len(resources) == 8
            and all(
                x["namespace"] == "devops-v2"
                and x["status"] == "Synced"
                and not x.get("requiresPruning")
                for x in resources
            ),
            "Unexpected resources",
        )
    role = next(yaml.safe_load_all((APP / "patch.yaml").read_text()))
    if adopted:
        for filename in ("read.yaml", "patch.yaml"):
            expected, binding = yaml.safe_load_all((APP / filename).read_text())
            for item, fields in ((expected, ("rules",)), (binding, ("roleRef", "subjects"))):
                live = json.loads(
                    kubectl(
                        "get",
                        item["kind"],
                        item["metadata"]["name"],
                        "-ojson",
                        namespace="devops-v2",
                    )
                )
                require(all(live[key] == item[key] for key in fields), f"RBAC drift: {filename}")
    for rule in role["rules"]:
        resource = (rule["resources"][0] + "." + rule["apiGroups"][0]).rstrip(".")
        for name in rule["resourceNames"]:
            target = f"{resource}/{name}"
            access(CONTROLLER, "patch", target, adopted)
            for verb in ("update", "delete"):
                access(CONTROLLER, verb, target)
        access(CONTROLLER, "patch", resource + "/other")
        access(CONTROLLER, "create", resource)
    for sa in (CONTROLLER, "argocd-server", "argocd-repo-server"):
        for verb in ("get", "list", "watch"):
            access(sa, verb, "secrets")
        if sa != CONTROLLER:
            access(sa, "patch", "deployments.apps/devops-demo")
    access(CONTROLLER, "patch", "deployments.apps/devops-demo", ns="monitoring")
    access(CONTROLLER, "get", "deployments.apps/devops-demo", adopted)
    print("Registration, Application and RBAC OK:", mode)


if __name__ == "__main__":
    verify(sys.argv[1])
