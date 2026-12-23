"""Check the adopted state and build a future Application locally, without Kubernetes access."""

import copy
import re
import subprocess
import sys

import yaml

from scripts.policy.split import APP, PLAN, ROOT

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
        or spec["syncPolicy"] != {"syncOptions": OPTIONS}
        or spec["ignoreDifferences"]
        != [
            dict(
                group="apps", kind="Deployment", name="devops-demo", jsonPointers=["/spec/replicas"]
            )
        ]
    ):
        raise ValueError("Unexpected ownership, sync mode or HPA exclusions")
    policies = list(yaml.safe_load_all((PLAN.parent / "admission/policies.yaml").read_text()))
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


def candidate():
    verify(APP, list(yaml.safe_load_all((PLAN.parent / "admission/bindings.yaml").read_text())))
    ops = yaml.safe_load((PLAN / "automation.patch").read_text())
    if ops != [
        dict(op="test", path="/spec/source/helm/valuesObject/ownership", value="application"),
        dict(op="test", path="/spec/syncPolicy", value={"syncOptions": OPTIONS}),
        dict(
            op="add",
            path="/spec/syncPolicy/automated",
            value=dict(enabled=True, selfHeal=True, prune=False, allowEmpty=False),
        ),
    ]:
        raise ValueError("Review automation patch")
    result = copy.deepcopy(APP)
    result["spec"]["syncPolicy"]["automated"] = ops[-1]["value"]
    return result


if __name__ == "__main__":
    preview = candidate()
    if sys.argv[1:] == ["--preview"]:
        print(yaml.safe_dump(preview, sort_keys=False))
    elif sys.argv[1:]:
        raise SystemExit("Only --preview is supported")
    else:
        print("Manual Application, seven Deny bindings and offline automation patch OK")
