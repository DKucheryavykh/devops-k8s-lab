"""Run only on a fresh disposable policy-test cluster. Requires HTTPRoute CRD and the local fixture B."""

import json
import os
import subprocess
import time
from pathlib import Path

import yaml

from scripts.policy import split

ROOT = Path(__file__).resolve().parents[2]

B = "sha256:729b9406a044fbd2f7d22df5f5d78be3d7434541929662085e682cda4b82b2fc"
LAB = "devops-lab-policy-test"
NS = "devops-v2"
APP = "devops-demo"
VAP = "validatingadmissionpolicies.admissionregistration.k8s.io"
BIND = "validatingadmissionpolicybindings.admissionregistration.k8s.io"
DIR = ROOT / "gitops/admission"


def run(*args, data=None, probe=False):
    result = subprocess.run(
        ["kubectl", "--context", "kind-" + LAB, "-n", NS, *args],
        input=data,
        text=True,
        capture_output=True,
        timeout=12,
    )
    if probe:
        return result
    if result.returncode:
        raise RuntimeError(result.stderr[:450])
    return result.stdout.strip()


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def wait(check):
    start = time.monotonic()
    while not check():
        if time.monotonic() - start > 20:
            raise TimeoutError("admission propagation")
        time.sleep(0.5)


def fixtures():
    docs = list(split.verify().values())
    run("create", "namespace", NS)
    run("create", "-f", "-", data=yaml.safe_dump_all(docs))
    run("create", "cm", "unrelated", "--from-literal=key=test")
    run("create", "cm", APP + "-config", "--from-literal=key=test", "--namespace=default")


def cases():
    dep = "deployment/" + APP
    svc = "service/" + APP
    cm = "configmap/" + APP + "-config"
    deny = "networkpolicy/" + APP + "-deny"
    http = "networkpolicy/" + APP + "-http"
    for target in [dep, svc, cm, deny, http]:
        yield (
            "tracking-" + target,
            target,
            "/metadata/annotations",
            {"argocd.argoproj.io/tracking-id": "probe"},
            "",
            "",
        )
    yield "scale", dep, "/spec/replicas", 1, "", "scale"
    yield "status", dep, "/status/conditions", [], "", "status"
    yield "message", cm, "/data/APP_MESSAGE", "approved", "", ""
    yield "checksum", dep, "/spec/template/metadata/annotations/checksum~1config", "a" * 64, "", ""
    yield "other-name", "configmap/unrelated", "/data/test", "ok", "", ""
    yield "other-namespace", cm, "/data/test", "ok", "", "default"
    for name, path, value in [
        ("selector", "selector", {"app": "other"}),
        ("nodeport", "type", "NodePort"),
        ("port", "ports/0/port", 81),
        ("external", "externalIPs", ["192.0.2.1"]),
    ]:
        yield name, svc, "/spec/" + path, value, "service-spec", ""
    yield (
        "deny-selector",
        deny,
        "/spec/podSelector",
        {"matchLabels": {"app": "other"}},
        "network-spec",
        "",
    )
    yield "allow-all", http, "/spec/ingress", [{}], "network-spec", ""
    yield "open-egress", deny, "/spec/egress", [{}], "network-spec", ""
    for name, path, value in [
        ("env", "data/APP_ENV", "dev"),
        ("inject", "data/OTHER", "bad"),
        ("long", "data/APP_MESSAGE", "a" * 257),
        ("binary", "binaryData", {"example": "YQ=="}),
    ]:
        yield (
            name,
            cm,
            "/" + path,
            value,
            "config-options" if name == "binary" else "config-data",
            "",
        )
    base = "/spec/template/spec/"
    c = "containers/0/"
    for name, path, value in [
        ("uid", "securityContext/runAsUser", 0),
        (
            "privileged",
            c + "securityContext",
            {"privileged": True, "allowPrivilegeEscalation": True},
        ),
        ("write-root", c + "securityContext/readOnlyRootFilesystem", False),
        ("sa", "serviceAccountName", "other"),
        ("token", "automountServiceAccountToken", True),
        (
            "secret-env",
            c + "env/-",
            {
                "name": "FROM_ENV",
                "valueFrom": {"secretKeyRef": {"name": "fixture", "key": "example"}},
            },
        ),
        ("secret-envfrom", c + "envFrom/-", {"secretRef": {"name": "fixture"}}),
        ("secret-volume", "volumes/-", {"name": "extra", "secret": {"secretName": "fixture"}}),
        (
            "projected",
            "volumes/-",
            {"name": "extra", "projected": {"sources": [{"secret": {"name": "fixture"}}]}},
        ),
        ("pull-secret", "imagePullSecrets", [{"name": "fixture"}]),
        ("sidecar", "containers/-", {"name": "extra", "image": "example.invalid/test:1"}),
        ("init", "initContainers", [{"name": "init", "image": "example.invalid/test:1"}]),
        ("command", c + "command", ["other"]),
        ("tag", c + "image", "ghcr.io/dkucheryavykh/devops-k8s-lab:v1"),
        ("digest", c + "image", "ghcr.io/dkucheryavykh/devops-k8s-lab@sha256:" + "a" * 64),
        ("repository", c + "image", "example.invalid/other@sha256:" + "a" * 64),
    ]:
        rule = "image" if name in ("tag", "digest", "repository", "sidecar") else "pod-spec"
        yield name, dep, base + path, value, rule, ""
        if rule == "pod-spec":
            yield "mixed-" + name, dep, base + path, value, rule, ""
    for name, r, path, value, rule in [
        ("release", dep, base + c + "image", split.IMAGE + B, ""),
        ("strategy", dep, "/spec/strategy/rollingUpdate/maxUnavailable", 1, "pod-spec"),
        ("labels", dep, "/spec/template/metadata/labels/additional", "x", "pod-labels"),
        (
            "annotation",
            dep,
            "/spec/template/metadata/annotations/sidecar",
            "inject",
            "template-annotations",
        ),
        (
            "route",
            "httproute/" + APP,
            "/spec/rules/0/matches/0/path/value",
            "/metrics",
            "route-spec",
        ),
        ("target", "hpa/" + APP, "/spec/maxReplicas", 7, "hpa-spec"),
        ("availability", "pdb/" + APP, "/spec/minAvailable", 1, "pdb-spec"),
    ]:
        yield name, r, path, value, rule, ""
    for r in ("httproute", "hpa", "pdb"):
        yield (
            r + "-status",
            r + "/" + APP,
            "/status",
            {"parents": []} if r == "httproute" else {},
            "",
            "status",
        )


def request(case):
    _, resource, path, value, _, sub = case
    ops = [dict(op="add", path=path, value=value)]
    if case[0].startswith("mixed-"):
        ops.append(
            dict(
                op="replace",
                path="/spec/template/spec/containers/0/image",
                value=split.IMAGE + B,
            )
        )
    patch = json.dumps(ops)
    extra = ["--namespace=default"] if sub == "default" else ["--subresource=" + sub] if sub else []
    return run(
        "patch",
        resource,
        "--type=json",
        "-p",
        patch,
        "--dry-run=server",
        "-o",
        "name",
        *extra,
        probe=True,
    )


def matrix(mode):
    for case in cases():
        name, _, _, _, rule, _ = case
        result = request(case)
        marker = "lab-deny-" + rule
        expected = mode if rule and mode in ("WARN", "DENY") else "ALLOW"
        if expected == "DENY":
            ok = (
                result.returncode != 0
                and marker in result.stderr
                and "ValidatingAdmissionPolicy" in result.stderr
                and "denied request" in result.stderr
            )
        elif expected == "WARN":
            ok = result.returncode == 0 and marker in result.stderr and "Warning:" in result.stderr
        else:
            ok = (
                result.returncode == 0
                and "ValidatingAdmissionPolicy" not in result.stderr
                and "lab-deny-" not in result.stderr
            )
        require(ok, f"{mode} {name} unexpected: {result.stderr[:500]}")
        print(
            mode,
            name,
            expected,
            result.stderr.strip().replace("\n", " ") if rule and expected != "ALLOW" else "",
            flush=True,
        )


def main():
    require(
        os.environ.get("KUBECONFIG") and ":" not in os.environ["KUBECONFIG"],
        "dedicated kubeconfig required",
    )
    require(run("get", "nodes", "-o", "name") == "node/" + LAB + "-control-plane", "wrong cluster")
    require(not run("get", BIND, "-o", "name"), "expected clean bindings")
    policies = list(yaml.safe_load_all((DIR / "policies.yaml").read_text()))
    for p in policies:
        if p["metadata"]["name"] == "lab-demo-deployment":
            allow = next(v for v in p["spec"]["variables"] if v["name"] == "allowedImages")
            require(
                json.loads(allow["expression"]) == [split.IMAGE + split.A], "unexpected allowlist"
            )
            allow["expression"] = json.dumps([split.IMAGE + split.A, split.IMAGE + B])
    run("apply", "-f", "-", data=yaml.safe_dump_all(policies))

    def checked():
        items = json.loads(run("get", VAP, "-ojson"))["items"]
        require(len(items) == 7, "unexpected policies")
        for i in items:
            status = i.get("status", {})
            if (
                status.get("observedGeneration") != i["metadata"]["generation"]
                or "typeChecking" not in status
            ):
                return False
            require(not status["typeChecking"].get("expressionWarnings"), "CEL type warnings")
        return True

    wait(checked)
    if not run("get", "ns", NS, "--ignore-not-found", "-oname"):
        fixtures()
    matrix("BASE")
    bindings = list(yaml.safe_load_all((DIR / "bindings.yaml").read_text()))
    for mode in ["WARN", "DENY"]:
        for b in bindings:
            b["spec"]["validationActions"] = [mode.title(), "Audit"]
        run("apply", "-f", "-", data=yaml.safe_dump_all(bindings))
        wait(
            lambda mode=mode: all(
                "lab-deny-" + c[4] in (r := request(c)).stderr
                and (r.returncode == 0) == (mode == "WARN")
                for c in cases()
                if c[0] in ("selector", "allow-all", "inject", "uid")
            )
        )
        matrix(mode)
    print("PASS: test-only Deny bindings retained for Argo integration")


if __name__ == "__main__":
    main()
