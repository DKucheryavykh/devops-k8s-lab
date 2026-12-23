"""Offline tests. Never call a real cluster, Docker, Helm or registry."""

import base64
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location("under_test", ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def reg():
    return load("gitops/argocd/registration.py")


def registration(reg, **overrides):
    return {
        "metadata": {"name": reg.NAME, "labels": {reg.LABEL: "cluster"}},
        "data": {
            k: base64.b64encode(v.encode()).decode() for k, v in (reg.TARGET | overrides).items()
        },
    }


def test_registration_create_readback_and_repeat(reg):
    calls = []
    items = []

    def api(*args, data=None):
        calls.append(args[:2])
        if args[:2] == ("get", "secrets"):
            return json.dumps({"items": items})
        if args[:2] == ("get", "cm"):
            return b""
        assert args == ("create", "-f", "-")
        assert json.loads(data)["stringData"] == {
            "name": "devops-v2-local",
            "server": "https://kubernetes.default.svc",
            "namespaces": "devops-v2",
            "project": "devops-lab",
            "clusterResources": "false",
            "config": "{}",
        }
        items.append(registration(reg))

    reg.kubectl = api
    reg.prepare()
    reg.prepare()
    assert calls == [
        ("get", "secrets"),
        ("get", "cm"),
        ("create", "-f"),
        ("get", "secrets"),
        ("get", "secrets"),
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"namespaces": "*"},
        {"project": "default"},
        {"clusterResources": "true"},
        {"config": "unexpected"},
        {"extra": "unknown"},
    ],
)
def test_foreign_registration_never_overwritten(reg, change):
    reg.registrations = lambda: [registration(reg, **change)]
    reg.kubectl = Mock(side_effect=AssertionError)
    with pytest.raises(SystemExit):
        reg.prepare()


def test_duplicates_and_missing_registration(reg):
    reg.registrations = lambda: [registration(reg)] * 2
    with pytest.raises(SystemExit):
        reg.prepare()
    reg.registrations = lambda: []
    reg.kubectl = Mock(return_value=b"configmap/argocd-cm")
    with pytest.raises(SystemExit):
        reg.prepare()
    assert reg.kubectl.call_count == 1
    reg.kubectl = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        reg.prepare()


@pytest.mark.parametrize("case", ["deletion", "liveness", "readiness", "rollout", "drain"])
def test_primary_refuses_before_any_command(monkeypatch, case):
    monkeypatch.setenv("LAB_CLUSTER", "devops-lab-v2")
    mod = load("scripts/k8s/verify.py")
    mod.run = Mock(side_effect=AssertionError)
    with pytest.raises(SystemExit, match="GitOps"):
        getattr(mod, case)()
    mod.run.assert_not_called()


def test_acceptance_requires_positive_identity(monkeypatch):
    monkeypatch.setenv("LAB_CLUSTER", "devops-lab-v2-acceptance")
    mod = load("scripts/k8s/verify.py")
    nodes = {
        "items": [{"metadata": {"name": n}} for n in mod.WORKERS | {mod.CLUSTER + "-control-plane"}]
    }
    meta = {"meta.helm.sh/release-name": "devops-demo"}
    mod.get = lambda kind, *args: nodes if kind == "nodes" else {"metadata": {"annotations": meta}}
    mod.k = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        mod.require_acceptance()
    mod.k = Mock(return_value="crd/applications.argoproj.io")
    with pytest.raises(SystemExit):
        mod.require_acceptance()
    mod.k = Mock(return_value="")
    mod.require_acceptance()
    meta["argocd.argoproj.io/tracking-id"] = "managed"
    with pytest.raises(SystemExit):
        mod.require_acceptance()
    nodes["items"].pop()
    with pytest.raises(SystemExit):
        mod.require_acceptance()


@pytest.mark.parametrize("case", ["alert", "scale"])
def test_legacy_monitoring_mutations(monkeypatch, case):
    mod = load("monitoring/scripts/check.py")
    monkeypatch.setattr(sys, "argv", ["check.py", "status", case])
    mod.get = Mock(side_effect=AssertionError)
    with pytest.raises(SystemExit, match="GitOps"):
        mod.main()


def test_monitoring_status_allowed(monkeypatch):
    mod = load("monitoring/scripts/check.py")
    monkeypatch.setenv("KUBECONFIG", "dedicated")
    monkeypatch.setattr(sys, "argv", ["check.py", "status"])
    mod.get = lambda *a: {
        "items": [
            {"metadata": {"name": "devops-lab-v2-" + s}}
            for s in ("control-plane", "worker", "worker2")
        ]
    }
    check = Mock()
    mod.checks["status"] = check
    mod.main()
    check.assert_called_once()


def test_installers_stop_before_writes(tmp_path):
    # Only stubbed cluster tools can run.
    for name in ["timeout", "sort", "dirname", "grep"]:
        (tmp_path / name).symlink_to(shutil.which(name))

    def stub(name, cmd):
        f = tmp_path / name
        f.write_text("#!/bin/bash\n" + cmd + "\n")
        f.chmod(0o700)

    stub("kind", "echo devops-lab-v2")
    stub(
        "kubectl",
        """case "$*" in
 *"get nodes"*) printf 'node/devops-lab-v2-%s\\n' control-plane worker worker2 ;;
 *"get ns argocd"*) exit 0 ;;
 *"get crd "*) echo crd/applications.argoproj.io ;;
 *"get crd/"*) echo argocd:argocd ;;
 *"get applications.argoproj.io"*) echo application/devops-demo ;;
 *) exit 91 ;;
esac""",
    )
    env = {"PATH": str(tmp_path), "HOME": str(tmp_path), "KUBECONFIG": str(tmp_path / "fresh")}
    for path, reason in [
        ("scripts/k8s/bootstrap.sh", "Cluster already exists"),
        ("gitops/argocd/install.sh", "existing applications detected"),
    ]:
        result = subprocess.run(
            ["/bin/bash", path], env=env, cwd=ROOT, capture_output=True, text=True, timeout=5
        )
        assert result.returncode and reason in (result.stdout + result.stderr)


def test_no_parallel_writers():
    monitor = (ROOT / "monitoring/scripts/install.sh").read_text()
    assert "devops-demo" not in monitor and "stack.sh" in monitor
    stack = (ROOT / "monitoring/scripts/stack.sh").read_text()
    assert "upgrade --install monitoring " in stack and "helm/devops-demo" not in stack
    install = (ROOT / "gitops/argocd/install.sh").read_text()
    assert install.index("registration.py prepare") < install.index("h upgrade")
