"""Check release invariants against the exact API server's OpenAPI v2 schema."""

import json
import sys
from pathlib import Path

import yaml

FIELDS = {
    "io.k8s.api.core.v1.PodSpec": ("pod", "priorPod", {"containers"}),
    "io.k8s.api.core.v1.Container": ("app", "priorApp", {"image"}),
    "io.k8s.api.apps.v1.DeploymentSpec": ("spec", "priorSpec", {"template", "replicas"}),
}


def comparisons(definitions):
    for type_name, (current, previous, skip) in FIELDS.items():
        fields = sorted(set(definitions[type_name]["properties"]) - skip)
        for field in fields:
            yield f"variables.{current}.?{field} == variables.{previous}.?{field}"


def check(definitions):
    source = Path(__file__).resolve().parents[2] / "gitops/admission/policies.yaml"
    dep = next(
        d
        for d in yaml.safe_load_all(source.read_text())
        if d["metadata"]["name"] == "lab-demo-deployment"
    )["spec"]
    actual = {
        term.strip()
        for v in dep["validations"]
        if v["message"] == "lab-deny-pod-spec"
        for term in v["expression"].split("&&")
    }
    expected = set(comparisons(definitions))
    if expected != actual:
        raise SystemExit(f"Review schema drift before deploying: {sorted(actual ^ expected)}")
    print("Protected API fields:", len(expected))


if __name__ == "__main__":
    check(json.load(sys.stdin)["definitions"])
