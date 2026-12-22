"""Run selected destructive lab checks only on the dedicated kind cluster."""

import http.client
import json
import math
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

NS = "devops-v2"
APP = "devops-demo"
CLUSTER = os.environ.get("LAB_CLUSTER", "devops-lab-v2")
if CLUSTER not in {"devops-lab-v2", "devops-lab-v2-acceptance"}:
    raise SystemExit("Unsupported lab cluster")
CTX = "kind-" + CLUSTER
WORKERS = {CLUSTER + "-worker", CLUSTER + "-worker2"}
PORT = 18082 if CLUSTER.endswith("-acceptance") else 18081
IMAGE = "devops-lab-v2-app:2.0.0-" + ("acceptance" if PORT == 18082 else "local")
clock = time.monotonic


def run(*cmd, data=None):
    return subprocess.check_output(cmd, input=data, text=True, timeout=195).strip()


def k(*args, ns=NS, data=None):
    return run("kubectl", "--context", CTX, "-n", ns, *args, data=data)


def get(*args, ns=NS):
    return json.loads(k("get", *args, "-ojson", ns=ns))


def inside(name, code, ns=NS):
    return k("exec", name, "--", "python", "-c", code, ns=ns)


def pods():
    return {
        p["metadata"]["name"]: p
        for p in get("pods", "-l", "app.kubernetes.io/instance=" + APP)["items"]
    }


def wait(test, limit=120):
    start = clock()
    while clock() - start < limit:
        if test():
            print("condition_s", round(clock() - start, 3))
            return
        time.sleep(1)
    raise TimeoutError(test)


def endpoints():
    return {
        e["targetRef"]["name"]: e["conditions"]["ready"]
        for s in get("endpointslices", "-l", "kubernetes.io/service-name=" + APP)["items"]
        for e in s["endpoints"]
    }


def stable():
    ep = endpoints()
    return len(ep) == 3 and all(ep.values()) and set(ep) == set(pods())


def security():
    print(k("top", "pods"))
    for name, pod in pods().items():
        c = pod["spec"]["containers"][0]
        print(name, pod["spec"]["nodeName"], c["securityContext"], c["resources"])
        assert pod["spec"]["automountServiceAccountToken"] is False
        assert pod["spec"]["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
        print(
            inside(
                name,
                """
import os
from pathlib import Path
s=dict(line.split(':',1) for line in Path('/proc/1/status').read_text().splitlines())
print(os.getuid(),os.getgid(),{k:s[k] for k in ('NoNewPrivs','Seccomp','CapEff')})
assert os.getuid()==os.getgid()==10001
assert [int(s[k]) for k in ('NoNewPrivs','Seccomp','CapEff')]==[1,2,0]
cpu,period=map(int,Path('/sys/fs/cgroup/cpu.max').read_text().split())
ram=int(Path('/sys/fs/cgroup/memory.max').read_text())
print(cpu,period,ram)
assert cpu/period==0.5 and ram==192*1024**2
assert os.statvfs('/').f_flag & os.ST_RDONLY
p=Path('/tmp/security-test')
p.touch(exist_ok=False)
p.unlink()
print('readonly root, writable tmp',os.listdir(os.environ['PROMETHEUS_MULTIPROC_DIR']))
""",
            )
        )


def policy():
    created = []
    clients = []
    try:
        for ns in ("monitoring", "lab-denied"):
            if not k("get", "ns", ns, "--ignore-not-found", "-oname"):
                print(k("create", "namespace", ns))
                created.append(ns)
        for ns, label, name in [
            ("monitoring", "prometheus", "check-yes"),
            ("monitoring", "other", "check-label"),
            ("lab-denied", "prometheus", "check-ns"),
        ]:
            c = dict(
                name="client",
                image=IMAGE,
                imagePullPolicy="Never",
                command=["python", "-m", "http.server", "8000", "--directory", "/tmp"],
                securityContext=dict(
                    allowPrivilegeEscalation=False,
                    readOnlyRootFilesystem=True,
                    capabilities={"drop": ["ALL"]},
                ),
            )
            spec = dict(
                containers=[c],
                automountServiceAccountToken=False,
                activeDeadlineSeconds=240,
                securityContext=dict(
                    runAsNonRoot=True,
                    runAsUser=10001,
                    runAsGroup=10001,
                    seccompProfile={"type": "RuntimeDefault"},
                ),
            )
            obj = dict(
                apiVersion="v1",
                kind="Pod",
                metadata=dict(name=name, labels={"app.kubernetes.io/name": label}),
                spec=spec,
            )
            print(k("create", "-f", "-", ns=ns, data=json.dumps(obj)))
            clients.append((ns, name))
        for ns, name in clients:
            k("wait", "--for=condition=Ready", "pod/" + name, "--timeout=60s", ns=ns)

        def check(ns, name, target, expected):
            code = f"""import urllib.request
try: print(urllib.request.urlopen('http://{target}',timeout=3).status)
except urllib.error.URLError as e:
    if not isinstance(e.reason,TimeoutError): raise
    print('timeout')
"""
            actual = inside(name, code, ns)
            print(ns, name, target, actual)
            assert actual == expected

        target = next(iter(pods().values()))["status"]["podIP"] + ":8080/metrics"
        for ns, name in clients:
            check(ns, name, target, "200" if name == "check-yes" else "timeout")
        target = get("pod", "check-yes", ns="monitoring")["status"]["podIP"] + ":8000/"
        check("lab-denied", "check-ns", target, "200")
        check(NS, next(iter(pods())), target, "timeout")
    finally:
        for ns, name in clients:
            k("delete", "pod", name, "--wait=false", ns=ns)
        for ns in created:
            k("delete", "ns", ns, "--wait=false")


def request(path="/"):
    start = clock()
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
    try:
        conn.request("GET", path, headers={"Host": "app.lab.test"})
        response = conn.getresponse()
        body = response.read()
        data = json.loads(body) if response.status == 200 and path == "/" else {}
        return (
            response.status,
            data.get("hostname"),
            data.get("message"),
            (clock() - start) * 1000,
        )
    except (OSError, ValueError, http.client.HTTPException) as error:
        return type(error).__name__, None, None, (clock() - start) * 1000
    finally:
        conn.close()


def report(rows):
    times = sorted(r[3] for r in rows)
    errors = sum(r[0] != 200 or not r[1] for r in rows)
    print(
        "n",
        len(rows),
        "errors",
        errors,
        "status",
        dict(Counter(r[0] for r in rows)),
        "hosts",
        dict(Counter(r[1] for r in rows)),
        "messages",
        dict(Counter(r[2] for r in rows)),
        "p50/p95/p99_ms",
        [round(times[math.ceil(p * len(times)) - 1], 3) for p in (0.5, 0.95, 0.99)],
    )
    return errors


def snapshot():
    result = {}
    for name, p in pods().items():
        values = inside(
            name,
            """
from urllib.request import urlopen
from prometheus_client.parser import text_string_to_metric_families
samples=[s for f in text_string_to_metric_families(urlopen('http://127.0.0.1:8080/metrics',timeout=3).read().decode()) for s in f.samples if s.labels.get('route')=='/' and s.labels.get('method')=='GET']
for metric in ('app_requests_total','app_request_duration_seconds_count','app_request_duration_seconds_bucket','app_request_duration_seconds_sum'):
    print(next(s.value for s in samples if s.name==metric and s.labels.get('status_class','2xx')=='2xx' and s.labels.get('le','+Inf')=='+Inf'))
""",
        )
        result[name] = (
            p["metadata"]["uid"],
            p["status"]["podIP"],
            *map(float, values.split()),
        )
    print(result)
    return result


def gateway():
    for path in ("/metrics", "/metrics?x=1", "/%6Detrics", "/health"):
        status = request(path)[0]
        print(path, status)
        assert status in (403, 404)
    before = snapshot()
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda _: request(), range(1000)))
    errors = report(rows)
    after = snapshot()
    assert not errors and before.keys() == after.keys()
    for name, b in before.items():
        a = after[name]
        count = sum(r[1] == name for r in rows)
        assert count and a[:2] == b[:2] and a[-1] > b[-1]
        assert all(a[i] - b[i] == count for i in (2, 3, 4))


@contextmanager
def traffic():
    rows = []
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            rows.append(request())
            stop.wait(0.08)

    thread = threading.Thread(target=loop)
    thread.start()
    time.sleep(1)
    start = clock()
    try:
        yield
    finally:
        print("operation_s", round(clock() - start, 3))
        stop.set()
        thread.join()
        errors = report(rows)
    assert not errors


DISRUPTIVE = {"deletion", "liveness", "readiness", "rollout", "drain"}


def require_acceptance():
    # Ownership is a policy, never inferred from an absent Application or failed API.
    if CTX != "kind-devops-lab-v2-acceptance":
        raise SystemExit("GitOps: disruptive checks require a separate acceptance cluster")
    names = {node["metadata"]["name"] for node in get("nodes")["items"]}
    if names != WORKERS | {CLUSTER + "-control-plane"}:
        raise SystemExit("Unexpected acceptance nodes")
    if k("get", "crd", "applications.argoproj.io", "--ignore-not-found", "-oname"):
        raise SystemExit("Argo CD detected on acceptance cluster")
    meta = get("deployment", APP)["metadata"].get("annotations", {})
    if "argocd.argoproj.io/tracking-id" in meta or meta.get("meta.helm.sh/release-name") != APP:
        raise SystemExit("Unexpected Deployment ownership")


def deletion():
    require_acceptance()
    name = next(iter(pods()))
    with traffic():
        print(k("delete", "pod", name, "--wait=false"))
        wait(lambda: name not in pods() and stable())


def liveness():
    """Block only Gunicorn workers in one acceptance Pod, leaving the master running."""
    require_acceptance()
    name, pod = next(iter(pods().items()))
    uid = pod["metadata"]["uid"]
    before = pod["status"]["containerStatuses"][0]
    probe = pod["spec"]["containers"][0]["livenessProbe"]
    print(name, uid, before["restartCount"], probe)
    assert probe["httpGet"]["path"] == "/health"
    start = clock()
    # Continue across Gunicorn's own worker timeout. A bounded injector resumes
    # remaining workers on timeout even if the kubectl client disconnects.
    code = """
import os, signal, time
from pathlib import Path
def signal_workers(sig):
    for pid in Path('/proc/1/task/1/children').read_text().split():
        try:
            if b'gunicorn' in Path('/proc',pid,'cmdline').read_bytes():
                os.kill(int(pid),sig)
        except (ProcessLookupError, FileNotFoundError):
            pass
end=time.monotonic()+85
try:
    while time.monotonic()<end:
        signal_workers(signal.SIGSTOP)
        time.sleep(0.1)
finally:
    signal_workers(signal.SIGCONT)
"""
    cmd = [
        "kubectl",
        "--context",
        CTX,
        "-n",
        NS,
        "exec",
        name,
        "--",
        "python",
        "-c",
        code,
    ]
    with ThreadPoolExecutor(1) as pool:
        fault = pool.submit(subprocess.run, cmd, timeout=105, capture_output=True)
        wait(lambda: endpoints().get(name) is False, 35)
        print("withdrawn_s", round(clock() - start, 3))
        wait(
            lambda: (
                get("pod", name)["status"]["containerStatuses"][0]["restartCount"]
                > before["restartCount"]
            ),
            110,
        )
        wait(stable, 60)
        print(
            "restored_s",
            round(clock() - start, 3),
            "injector_exit",
            fault.result().returncode,
        )
    current = get("pod", name)
    after = current["status"]["containerStatuses"][0]
    assert current["metadata"]["uid"] == uid and after["ready"]
    assert after["restartCount"] == before["restartCount"] + 1
    assert after["containerID"] != before["containerID"]
    print(
        "restartCount",
        after["restartCount"],
        "previous_exit",
        after["lastState"]["terminated"]["exitCode"],
    )
    events = get("events", "--field-selector", "involvedObject.uid=" + uid)["items"]
    for event in events:
        if event["reason"] in ("Killing", "Unhealthy"):
            print(event["reason"], event.get("count"), event["message"])
    assert any(
        e["reason"] == "Killing" and "liveness probe" in e["message"].lower() for e in events
    )
    wait(lambda: request()[1] == name, 30)


def readiness():
    require_acceptance()
    name, p = next(iter(pods().items()))
    uid = p["metadata"]["uid"]
    dns = "import socket; print(socket.gethostbyname('devops-demo.devops-v2.svc.cluster.local'))"

    def resolve():
        # Resolve from CoreDNS via a disposable unrestricted DNS client.
        return k("exec", "stage3-dns", "--", "python", "-c", dns, ns="default")

    ip = get("svc", APP)["spec"]["clusterIP"]
    client = dict(
        apiVersion="v1",
        kind="Pod",
        metadata={"name": "stage3-dns"},
        spec={
            "automountServiceAccountToken": False,
            "activeDeadlineSeconds": 300,
            "containers": [
                {
                    "name": "client",
                    "image": IMAGE,
                    "imagePullPolicy": "Never",
                    "command": ["sleep", "300"],
                }
            ],
        },
    )
    k("create", "-f", "-", ns="default", data=json.dumps(client))
    try:
        k("wait", "--for=condition=Ready", "pod/stage3-dns", ns="default")
        assert resolve() == ip
        with traffic():
            try:
                print(name, uid, ip)
                status = inside(
                    name,
                    """import http.client
open('/tmp/unready','w').close()
for path in ['/ready','/health']:
    c=http.client.HTTPConnection('localhost',8080,timeout=2)
    c.request('GET',path)
    print(c.getresponse().status)
""",
                )
                print(status)
                assert status.split() == ["500", "200"]
                wait(lambda: endpoints().get(name) is False, 30)
                print(endpoints(), resolve())
                assert resolve() == ip
                time.sleep(3)
                rows = [request() for _ in range(50)]
                assert not report(rows) and all(r[1] != name for r in rows)
            finally:
                inside(name, "import os; os.unlink('/tmp/unready')")
            wait(stable, 30)
            assert pods()[name]["metadata"]["uid"] == uid and resolve() == ip
            wait(lambda: request()[1] == name, 30)
    finally:
        k("delete", "pod", "stage3-dns", "--wait=false", ns="default")


def rollout():
    require_acceptance()

    def helm(*args):
        return run("helm", *args, "-n", NS, "--kube-context", CTX)

    def checksum():
        return get("deployment", APP)["spec"]["template"]["metadata"]["annotations"][
            "checksum/config"
        ]

    old = checksum()
    message = get("cm", APP + "-config")["data"]["APP_MESSAGE"]
    revision = json.loads(helm("history", APP, "-ojson"))[-1]["revision"]
    previous = set(pods())
    for args, expected in [
        (
            (
                "upgrade",
                APP,
                "helm/devops-demo",
                "--reuse-values",
                "--set-string",
                "config.appMessage=Stage3V2",
            ),
            "Stage3V2",
        ),
        (("rollback", APP, str(revision)), message),
    ]:
        with traffic():
            print(helm(*args, "--wait", "--timeout", "150s"))
            wait(lambda previous=previous: stable() and previous.isdisjoint(pods()))
            previous = set(pods())
            print(checksum(), previous)
            assert (checksum() == old) == (expected == message)
            wait(lambda expected=expected: request()[2] == expected)
            rows = [request() for _ in range(40)]
            assert (
                not report(rows)
                and {r[1] for r in rows} == previous
                and {r[2] for r in rows} == {expected}
            )
    print(helm("history", APP))


def drain():
    require_acceptance()
    counts = Counter(p["spec"]["nodeName"] for p in pods().values())
    print(counts, k("get", "pdb"))
    node = counts.most_common(1)[0][0]
    assert set(counts) == WORKERS and counts[node] == 2
    assert get("pdb", APP)["status"]["disruptionsAllowed"] == 1
    workloads = get("pods", "-A", "--field-selector", "spec.nodeName=" + node)["items"]
    for pod in workloads:
        meta = pod["metadata"]
        if meta["namespace"] not in (
            NS,
            "lab-edge",
            "kube-system",
            "local-path-storage",
        ):
            raise RuntimeError("Unexpected workload " + meta["name"])
    with traffic():
        try:
            print(
                k(
                    "drain",
                    node,
                    "--ignore-daemonsets",
                    "--delete-emptydir-data",
                    "--timeout=150s",
                )
            )
            wait(stable)
            print(k("get", "pods", "-owide"), k("get", "pdb"))
            assert all(p["spec"]["nodeName"] != node for p in pods().values())
        finally:
            print(k("uncordon", node))
        print(k("rollout", "restart", "deploy/" + APP))
        print(k("rollout", "status", "deploy/" + APP, "--timeout=120s"))
        wait(stable)
        print(k("get", "pods", "-owide"))
        assert {p["spec"]["nodeName"] for p in pods().values()} == WORKERS
    # Uncordon alone does not rebalance already running gateway pods.
    rebalance_edge()


def rebalance_edge():
    def ready():
        return {
            p["metadata"]["name"]: p["spec"]["nodeName"]
            for p in get("pods", "-l", "app.kubernetes.io/name=traefik", ns="lab-edge")["items"]
            if not p["metadata"].get("deletionTimestamp")
            and any(
                c["type"] == "Ready" and c["status"] == "True"
                for c in p["status"].get("conditions", [])
            )
        }

    wait(lambda: len(ready()) == 2)
    current = ready()
    print("edge before", current)
    if set(current.values()) != WORKERS:
        # Evict one Pod through the PDB. A full rollout may move both to the opposite worker.
        name = next(iter(current))
        obj = {
            "apiVersion": "policy/v1",
            "kind": "Eviction",
            "metadata": {"name": name, "namespace": "lab-edge"},
        }
        print(
            k(
                "create",
                "--raw",
                "/api/v1/namespaces/lab-edge/pods/" + name + "/eviction",
                "-f",
                "-",
                ns="lab-edge",
                data=json.dumps(obj),
            )
        )
        wait(lambda: set(ready().values()) == WORKERS, 60)
    print("edge after", ready())
    wait(lambda: request()[0] == 200, 30)


def hpa():
    start = clock()
    stop = threading.Event()

    def load():
        rows = []
        while not stop.is_set() and clock() - start < 110:
            rows.append(request())
        return rows

    scaled = False
    with ThreadPoolExecutor(10) as pool:
        jobs = [pool.submit(load) for _ in range(10)]
        try:
            while clock() - start < 110:
                time.sleep(8)
                print(round(clock() - start, 2), k("get", "hpa"), k("top", "pods"))
                if get("deployment", APP)["status"].get("readyReplicas", 0) > 3:
                    scaled = True
                    break
        finally:
            stop.set()
    errors = report([r for job in jobs for r in job.result()])
    assert scaled
    wait(stable, 240)
    print(k("get", "hpa"), k("get", "pods", "-owide"))
    assert not errors


if __name__ == "__main__":
    if not os.environ.get("KUBECONFIG") or ":" in os.environ["KUBECONFIG"] or sys.flags.optimize:
        raise SystemExit("Set a dedicated KUBECONFIG and disable Python optimization")
    cases = {
        fn.__name__: fn
        for fn in (
            security,
            policy,
            gateway,
            deletion,
            liveness,
            readiness,
            rollout,
            drain,
            hpa,
            rebalance_edge,
        )
    }
    if not sys.argv[1:] or set(sys.argv[1:]) - cases.keys():
        raise SystemExit("Select checks: " + " ".join(cases))
    if DISRUPTIVE.intersection(sys.argv[1:]):
        require_acceptance()
    assert {n["metadata"]["name"] for n in get("nodes")["items"]} == WORKERS | {
        CLUSTER + "-control-plane"
    }
    for case in sys.argv[1:]:
        print("START", case, time.ctime())
        wait(stable)
        cases[case]()
        print("PASS", case)
