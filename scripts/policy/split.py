"""Render disjoint ownership sets and verify every object against the combined release."""

import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "gitops/devops-v2"
APP = yaml.safe_load((PLAN / "application.yaml").read_text())
VALUES = APP["spec"]["source"]["helm"]["valuesObject"]
A = VALUES["image"]["digest"]
IMAGE = VALUES["image"]["repository"] + "@"


# Full immutable references verified at publication. Review both pins for each release window.
RELEASES = (
    "ghcr.io/dkucheryavykh/devops-k8s-lab@sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc",
    "ghcr.io/dkucheryavykh/devops-k8s-lab@sha256:dfe89c293e7782cb5d6b6ee490056bbbec03bcf3df51de3f6bd652b647886c11",
)


def check_images(expression, image=VALUES["image"]):
    if (
        json.loads(expression) != list(RELEASES)
        or image["repository"] + "@" + image["digest"] not in RELEASES
    ):
        raise ValueError("Unexpected image or release window")


def render(mode):
    values = dict(VALUES, ownership="combined")
    if mode in ("platform", "application"):
        overlay = yaml.safe_load((ROOT / f"helm/devops-demo/values-{mode}.yaml").read_text())
        if overlay != {"ownership": mode}:
            raise ValueError("invalid ownership overlay")
        values.update(overlay)
    elif mode != "combined":
        raise ValueError("unknown owner")
    raw = subprocess.check_output(
        [
            "helm",
            "template",
            "devops-demo",
            str(ROOT / "helm/devops-demo"),
            "-n",
            "devops-v2",
            "-f",
            "-",
        ],
        input=json.dumps(values),
        text=True,
        timeout=20,
    )
    objects = [x for x in yaml.safe_load_all(raw) if x]
    result = {(x["kind"], x["metadata"]["name"]): x for x in objects}
    if len(result) != len(objects):
        raise ValueError("duplicate objects")
    return result


def verify():
    combined = render("combined")
    platform = render("platform")
    app = render("application")
    if (
        set(platform)
        != {
            ("Service", "devops-demo"),
            ("NetworkPolicy", "devops-demo-http"),
            ("NetworkPolicy", "devops-demo-deny"),
        }
        or len(app) != 5
        or platform.keys() & app.keys()
        or platform | app != combined
    ):
        raise ValueError("ownership split changed resource set or content")
    role, binding = yaml.safe_load_all((PLAN / "patch.yaml").read_text())
    expected = {
        ("", "configmaps", "devops-demo-config"),
        ("apps", "deployments", "devops-demo"),
        ("autoscaling", "horizontalpodautoscalers", "devops-demo"),
        ("policy", "poddisruptionbudgets", "devops-demo"),
        ("gateway.networking.k8s.io", "httproutes", "devops-demo"),
    }
    rules = [
        dict(apiGroups=[g], resources=[r], resourceNames=[n], verbs=["patch"])
        for g, r, n in expected
    ]
    if len(role["rules"]) != len(rules) or any(r not in role["rules"] for r in rules):
        raise ValueError("unexpected patch scope")
    if binding["subjects"] != [
        dict(kind="ServiceAccount", namespace="argocd", name="argocd-application-controller")
    ] or binding["roleRef"] != dict(
        apiGroup="rbac.authorization.k8s.io", kind="Role", name="devops-demo-adopt"
    ):
        raise ValueError("unexpected binding")
    return combined


if __name__ == "__main__":
    print("Platform 3, application 5, intersection 0, identical union", len(verify()))
