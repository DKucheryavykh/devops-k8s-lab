"""Check the automation contract locally, without Kubernetes access."""

import re
import subprocess

import yaml

from scripts.policy.split import APP, PLAN, ROOT, check_images

FIRST_RELEASE = "9a6ed506934bee582c30bdf40f9eac4134c6c2b7"
OPTIONS = ["RespectIgnoreDifferences=true", "FailOnSharedResource=true"]


def verify(app, bindings):
    spec = app["spec"]
    src = spec["source"]
    revision = src["targetRevision"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Require full source commit")
    for older, newer in [(FIRST_RELEASE, revision), (revision, "HEAD")]:
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", older, newer],
            cwd=ROOT,
            check=True,
            timeout=15,
        )
    if (
        src["path"] != "helm/devops-demo"
        or src["helm"]["valuesObject"].get("ownership") != "application"
        or spec["syncPolicy"]
        != {
            "syncOptions": OPTIONS,
            "automated": dict(enabled=True, selfHeal=True, prune=False, allowEmpty=False),
        }
        or spec["ignoreDifferences"]
        != [
            dict(
                group="apps", kind="Deployment", name="devops-demo", jsonPointers=["/spec/replicas"]
            )
        ]
    ):
        raise ValueError("Unexpected ownership, sync mode or HPA exclusions")
    policies = list(yaml.safe_load_all((PLAN.parent / "admission/policies.yaml").read_text()))
    deployment = next(p for p in policies if p["metadata"]["name"] == "lab-demo-deployment")
    check_images(
        next(
            v["expression"] for v in deployment["spec"]["variables"] if v["name"] == "allowedImages"
        ),
        src["helm"]["valuesObject"]["image"],
    )
    names = {p["metadata"]["name"] for p in policies if p["spec"]["failurePolicy"] == "Fail"}
    if (
        len(names) != 7
        or len(policies) != 7
        or len(bindings) != 7
        or {b["metadata"]["name"] for b in bindings} != names
    ):
        raise ValueError("Incomplete admission inventory")
    for b in bindings:
        if b["spec"] != dict(policyName=b["metadata"]["name"], validationActions=["Deny", "Audit"]):
            raise ValueError("Unexpected admission binding")


if __name__ == "__main__":
    verify(APP, list(yaml.safe_load_all((PLAN.parent / "admission/bindings.yaml").read_text())))
    print(
        "Automated sync and self-heal, no prune or empty, HPA exclusions and seven Deny bindings OK"
    )
