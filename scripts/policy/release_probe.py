"""Read-only Gateway sampler and per-pod release verification for kind v2."""

import argparse
import http.client
import json
import math
import os
import subprocess
import time
from pathlib import Path

from scripts.policy.split import RELEASES

CONFIGS = (
    "sha256:9bd4fc26967a9d5f9fe3c411bc7777ffee7415500c43dad258e709d0514d9f15",
    "sha256:6b0448154d0e8a5ea1b5a8d18a43aa95726a3a4204716b1c49031b3a2a4df245",
)
CTX = "kind-devops-lab-v2"


def run(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def marker(data):
    if data.get("service") != "devops-k8s-lab" or not data.get("hostname"):
        raise ValueError("unexpected response")
    if "release" not in data:
        return "A"
    if data["release"] != "B":
        raise ValueError("unknown release")
    return "B"


def sample(seconds):
    start = time.monotonic()
    times = []
    errors = 0
    while time.monotonic() - start < seconds:
        c = http.client.HTTPConnection("127.0.0.1", 18081, timeout=2)
        t = time.monotonic()
        status = 0
        name = version = ""
        try:
            c.request("GET", "/", headers={"Host": "app.lab.test"})
            response = c.getresponse()
            status = response.status
            data = json.loads(response.read())
            version = marker(data)
            name = data["hostname"]
        except (OSError, http.client.HTTPException, ValueError, AttributeError):
            pass
        finally:
            c.close()
        times.append((time.monotonic() - t) * 1000)
        errors += int(status != 200 or not version)
        print(json.dumps([t, status, version, name, times[-1]]), flush=True)
        time.sleep(0.25)
    times.sort()
    print(
        json.dumps(
            dict(
                total=len(times),
                errors=errors,
                ms_p50_p95_p99=[times[math.ceil(q * len(times)) - 1] for q in (0.5, 0.95, 0.99)],
            )
        )
    )
    if errors:
        raise SystemExit(1)


def verify(version):
    if os.environ.get("KUBECONFIG") != str(Path.home() / ".kube/devops-lab-v2.yaml"):
        raise SystemExit("Use the v2 kubeconfig")
    cmd = ["kubectl", "--context", CTX, "-n", "devops-v2"]
    i = "AB".index(version)
    dep = json.loads(run(*cmd, "get", "deployment/devops-demo", "-ojson"))
    selector = ",".join(f"{k}={v}" for k, v in dep["spec"]["selector"]["matchLabels"].items())
    pods = json.loads(run(*cmd, "get", "pods", "-l", selector, "-ojson"))["items"]
    if len(pods) != dep["spec"]["replicas"] or len(pods) < 3:
        raise SystemExit("Wait for stable replicas")
    for p in pods:
        name = p["metadata"]["name"]
        node = p["spec"]["nodeName"]
        c = next(c for c in p["status"]["containerStatuses"] if c["name"] == "app")
        if (
            node not in ("devops-lab-v2-worker", "devops-lab-v2-worker2")
            or p["metadata"].get("deletionTimestamp")
            or not c["ready"]
            or c["imageID"] != RELEASES[i]
        ):
            raise SystemExit("Unexpected pod " + name)
        cri = json.loads(
            run(
                "docker",
                "exec",
                node,
                "crictl",
                "inspect",
                c["containerID"].removeprefix("containerd://"),
            )
        )["status"]
        if cri["imageId"] != CONFIGS[i] or cri["imageRef"] != RELEASES[i]:
            raise SystemExit("CRI mismatch " + name)
        data = json.loads(
            run(
                *cmd,
                "exec",
                name,
                "-c",
                "app",
                "--",
                "python",
                "-c",
                "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8080/', timeout=3).read().decode())",
            )
        )
        if marker(data) != version or data["hostname"] != name:
            raise SystemExit("HTTP mismatch " + name)
        print(name, version, c["imageID"], cri["imageId"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seconds", type=int)
    mode.add_argument("--verify", choices=["A", "B"])
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    elif 1 <= args.seconds <= 1800:
        sample(args.seconds)
    else:
        parser.error("Use 1..1800 seconds")
