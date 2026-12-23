"""Targeted server dry-runs on zero-replica fixtures in the isolated kind only."""

import json
import os
import subprocess
import time
import uuid
from contextlib import ExitStack

import yaml

from scripts.policy.split import IMAGE, ROOT, A, render

CTX = "kind-devops-lab-policy-test"
KEY = "kubectl.kubernetes.io/restartedAt"
MSG = "lab-deny-template-annotations"
NS = "annotation-" + uuid.uuid4().hex[:10]
NEXT = IMAGE + "sha256:" + "b" * 64


def run(*args, obj=None, probe=False):
    r = subprocess.run(
        ["kubectl", "--context", CTX, *args],
        input=json.dumps(obj) if obj else None,
        capture_output=True,
        text=True,
        timeout=25,
    )
    if not probe and r.returncode:
        raise RuntimeError(r.stderr)
    return r


def main():
    if (
        not os.getenv("KUBECONFIG")
        or ":" in os.environ["KUBECONFIG"]
        or run("get", "nodes", "-oname").stdout.strip()
        != "node/devops-lab-policy-test-control-plane"
    ):
        raise SystemExit("Expected isolated policy-test node")
    with ExitStack() as cleanup:

        def create(obj):
            run("create", "-f", "-", obj=obj)
            cleanup.callback(run, "delete", obj["kind"], obj["metadata"]["name"], "--wait=false")

        create(dict(apiVersion="v1", kind="Namespace", metadata=dict(name=NS)))
        for name in ("existing", "clean"):
            dep = render("application")["Deployment", "devops-demo"]
            dep["metadata"].update(namespace=NS, name=name)
            dep["spec"]["replicas"] = 0
            if name == "existing":
                dep["spec"]["template"]["metadata"]["annotations"][KEY] = "2026-12-23T00:00:00Z"
            run("create", "-f", "-", obj=dep)
        policy = next(
            x
            for x in yaml.safe_load_all((ROOT / "gitops/admission/policies.yaml").read_text())
            if x["metadata"]["name"] == "lab-demo-deployment"
        )
        policy["metadata"]["name"] = NS
        spec = policy["spec"]
        spec["matchConditions"][0]["expression"] = f'request.namespace == "{NS}"'
        spec["matchConstraints"]["resourceRules"][0]["resourceNames"] = ["existing", "clean"]
        allow = next(v for v in spec["variables"] if v["name"] == "allowedImages")
        if json.loads(allow["expression"]) != [IMAGE + A]:
            raise ValueError("unexpected production allowlist")
        allow["expression"] = json.dumps([IMAGE + A, NEXT])
        create(policy)
        create(
            dict(
                apiVersion=policy["apiVersion"],
                kind="ValidatingAdmissionPolicyBinding",
                metadata=dict(name=NS),
                spec=dict(policyName=NS, validationActions=["Deny", "Audit"]),
            )
        )

        def probe(name, annotations, image=None):
            template = {"metadata": {"annotations": annotations}}
            if image:
                template["spec"] = {"containers": [dict(name="app", image=image)]}
            return run(
                "-n",
                NS,
                "patch",
                "deployment",
                name,
                "--type=strategic",
                "--dry-run=server",
                "-p",
                json.dumps({"spec": {"template": template}}),
                probe=True,
            )

        for _ in range(20):
            if MSG in probe("clean", {KEY: "new"}).stderr:
                break
            time.sleep(0.5)
        status = json.loads(run("get", policy["kind"], NS, "-ojson").stdout)["status"]
        if status["typeChecking"].get("expressionWarnings"):
            raise ValueError(status)
        checksum = {"checksum/config": "1" * 64}
        for name, change, image, allowed in [
            ("clean", checksum, None, True),
            ("existing", checksum, None, True),
            ("existing", checksum, NEXT, True),
            ("clean", {KEY: "new"}, None, False),
            ("existing", {KEY: "new"}, None, False),
            ("existing", {KEY: None}, None, False),
            ("existing", {"extra": "x"}, None, False),
            ("existing", {KEY: "new"}, NEXT, False),
            ("existing", {"checksum/config": "bad"}, None, False),
        ]:
            r = probe(name, change, image)
            if not (
                r.returncode == 0 and not r.stderr
                if allowed
                else r.returncode != 0 and MSG in r.stderr and NS in r.stderr
            ):
                raise RuntimeError((name, change, r.stderr))
            print(name, list(change), bool(image), "ALLOW" if allowed else "DENY")


if __name__ == "__main__":
    main()
