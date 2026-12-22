"""Read-only checks by default. Disruptive lab checks require explicit names."""

import base64
from collections import Counter
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

CTX = "kind-devops-lab-v2"
APP = "devops-v2"
http = build_opener(ProxyHandler({}))
clock = time.monotonic


def kubectl(*args, ns="monitoring"):
    return ["kubectl", "--context", CTX, "-n", ns, *args]


def k(*args, ns="monitoring", timeout=45):
    return subprocess.check_output(
        kubectl(*args, ns=ns), timeout=timeout, text=True
    ).strip()


def get(*args, ns="monitoring"):
    return json.loads(k("get", *args, "-ojson", ns=ns))


def wait(fn, limit=100, delay=2):
    end = clock() + limit
    while clock() < end:
        result = fn()
        if result:
            return result
        time.sleep(delay)
    raise TimeoutError(fn.__name__)


@contextmanager
def forward(service, port):
    p = subprocess.Popen(
        kubectl(
            "port-forward", "--address=127.0.0.1", "svc/" + service, ":" + str(port)
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        import select

        if not select.select([p.stdout], [], [], 35)[0]:
            raise TimeoutError(service)
        match = re.search(r"127\.0\.0\.1:(\d+)", p.stdout.readline())
        if not match:
            raise RuntimeError(service)
        root = "http://127.0.0.1:" + match.group(1)

        def api(path, headers=None, **params):
            url = root + path + "?" + urlencode(params)
            with http.open(Request(url, headers=headers or {}), timeout=15) as response:
                return json.load(response)

        yield api
    finally:
        p.terminate()
        p.wait(timeout=10)


def query(api, expr, **args):
    result = api("/api/v1/query", query=expr, **args)
    assert result["status"] == "success"
    return result["data"]["result"]


def values(api, expr, by="pod", **args):
    return {
        r["metric"].get(by, "total"): float(r["value"][1])
        for r in query(api, expr, **args)
    }


def status():
    with forward("lab-prometheus", 9090) as api:
        targets = api("/api/v1/targets", state="active")["data"]["activeTargets"]
        print(
            "targets",
            Counter((t["labels"].get("service"), t["health"]) for t in targets),
        )
        for t in targets:
            if t["health"] != "up":
                print(t["labels"].get("job"), t["lastError"][:160])
        rules = api("/api/v1/rules")["data"]["groups"]
        names = {
            r["name"]: r["health"]
            for g in rules
            if g["name"] == "lab.sre"
            for r in g["rules"]
        }
        print("rules", names)
        for expr in [
            'up{namespace="devops-v2"}',
            'up{namespace="lab-edge"}',
            'kube_horizontalpodautoscaler_status_current_replicas{namespace="devops-v2"}',
            "count(traefik_entrypoint_requests_total)",
            "count(container_cpu_usage_seconds_total)",
        ]:
            print(expr, values(api, expr))
        assert len(names) == 7 and set(names.values()) == {"ok"}
        assert targets and all(t["health"] == "up" for t in targets)
        required = {
            "alloy",
            "loki",
            "lab-operator",
            "lab-prometheus",
            "lab-alertmanager",
            "lab-kubelet",
            "monitoring-grafana",
            "monitoring-kube-state-metrics",
            "monitoring-prometheus-node-exporter",
            "lab-coredns",
            "kubernetes",
        }
        assert required <= {t["labels"].get("service") for t in targets}
        replicas = get("deploy", "devops-demo", ns=APP)["spec"]["replicas"]
        assert 3 <= replicas <= 6
        for ns, count in [(APP, replicas), ("lab-edge", 2)]:
            up = values(api, 'up{namespace="' + ns + '"}')
            assert len(up) == count and all(x == 1 for x in up.values())


def main():
    if (
        not os.getenv("KUBECONFIG")
        or ":" in os.environ["KUBECONFIG"]
        or sys.flags.optimize
    ):
        raise SystemExit("Dedicated KUBECONFIG and assertions required")
    assert {n["metadata"]["name"] for n in get("nodes")["items"]} == {
        "devops-lab-v2-" + s for s in ("control-plane", "worker", "worker2")
    }
    if set(sys.argv[1:]) - checks.keys():
        raise SystemExit("Select checks from " + ", ".join(checks))
    for case in sys.argv[1:] or ["status"]:
        print("START", case)
        checks[case]()
        print("PASS", case)


def traffic(n):
    counts = Counter()
    for _ in range(n):
        r = http.open(
            Request("http://127.0.0.1:18081/", headers={"Host": "app.lab.test"}),
            timeout=4,
        )
        assert r.status == 200
        counts[json.load(r)["hostname"]] += 1
    return counts


def metrics():
    selector = '{namespace="devops-v2",route="/",method="GET"'
    count = "app_requests_total" + selector + ',status_class="2xx"}'
    hist = "app_request_duration_seconds_count" + selector + "}"
    bucket = "app_request_duration_seconds_bucket" + selector + "}"

    def uids():
        return {
            p["metadata"]["name"]: p["metadata"]["uid"]
            for p in get("pods", ns=APP)["items"]
        }

    with forward("lab-prometheus", 9090) as api:
        before = values(api, count)
        bh = values(api, hist)
        orig = uids()
        print("baseline", before, bh)
        assert len(orig) == 3 and set(before) == set(orig) == set(bh)
        counts = traffic(120)
        print("HTTP 200", counts)

        def complete():
            return values(api, count) == {p: v + counts[p] for p, v in before.items()}

        wait(complete, 45)
        print("after", values(api, count), values(api, hist))
        assert orig == uids() and set(orig) == set(counts)
        assert values(api, hist) == {p: v + counts[p] for p, v in bh.items()}
        t = time.time()
        rates = values(api, "sum by(le)(rate(" + bucket + "[2m]))", "le", time=t)
        pairs = sorted((float(b), n) for b, n in rates.items())
        assert (
            pairs
            and pairs[-1][1] > 0
            and all(a[1] <= b[1] for a, b in zip(pairs, pairs[1:]))
        )
        for q in [0.50, 0.95, 0.99]:
            target = q * pairs[-1][1]
            last = low = 0
            for bound, cumulative in pairs:
                if cumulative >= target:
                    estimate = (
                        low + (bound - low) * (target - last) / (cumulative - last)
                        if math.isfinite(bound)
                        else low
                    )
                    break
                last, low = cumulative, bound
            actual = values(
                api, f"histogram_quantile({q},sum by(le)(rate({bucket}[2m])))", time=t
            )["total"]
            print(q, "ms", actual * 1000, "from buckets", estimate * 1000)
            assert math.isclose(actual, estimate, rel_tol=1e-6)


def policies():
    # Verify identical Pod IPs from a permitted and an unlabelled client.
    targets = []
    for ns, port in [(APP, 8080), ("lab-edge", 9100)]:
        targets.append(
            get("pods", ns=ns)["items"][0]["status"]["podIP"] + ":" + str(port)
        )
    created = []
    try:
        for name, label in [("positive", "prometheus"), ("negative", "other")]:
            name = "lab-policy-" + name
            spec = dict(
                automountServiceAccountToken=False,
                activeDeadlineSeconds=180,
                securityContext=dict(
                    runAsNonRoot=True,
                    runAsUser=10001,
                    seccompProfile=dict(type="RuntimeDefault"),
                ),
                containers=[
                    dict(
                        name="test",
                        image="devops-lab-v2-app:2.0.0-obs",
                        imagePullPolicy="Never",
                        command=["sleep", "180"],
                        securityContext=dict(
                            readOnlyRootFilesystem=True,
                            allowPrivilegeEscalation=False,
                            capabilities=dict(drop=["ALL"]),
                        ),
                    )
                ],
            )
            data = json.dumps(
                dict(
                    apiVersion="v1",
                    kind="Pod",
                    metadata=dict(name=name, labels={"app.kubernetes.io/name": label}),
                    spec=spec,
                )
            )
            subprocess.run(
                kubectl("create", "-f", "-"),
                input=data,
                text=True,
                check=True,
                timeout=20,
            )
            created.append(name)
            k("wait", "--for=condition=Ready", "pod/" + name, "--timeout=40s")
            for ip in targets:
                code = f"""import urllib.request
try:print(urllib.request.urlopen('http://{ip}/metrics',timeout=3).status)
except urllib.error.URLError as e:
 if not isinstance(e.reason,TimeoutError):raise
 print('timeout')
"""
                result = k("exec", name, "--", "python", "-c", code)
                print(name, ip, result)
                assert result == ("200" if label == "prometheus" else "timeout")
    finally:
        for name in created:
            k("delete", "pod", name, "--wait=false")
    from urllib.error import HTTPError

    try:
        http.open(
            Request("http://127.0.0.1:18081/metrics", headers={"Host": "app.lab.test"}),
            timeout=4,
        )
    except HTTPError as e:
        print("external metrics", e.code)
        assert e.code == 404
    else:
        raise AssertionError("Metrics exposed")


def alert():
    names = [p["metadata"]["name"] for p in get("pods", ns=APP)["items"]]
    assert len(names) == 3
    start = clock()
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def notified(state):
        rows = k("logs", "deploy/lab-receiver", "--since-time=" + since)
        for row in rows.splitlines():
            if json.loads(row) == dict(
                route="/urgent", alert="ApplicationDown", status=state
            ):
                print(round(clock() - start, 2), "webhook", row)
                return True

    with forward("lab-prometheus", 9090) as api:

        def state():
            return next(
                r["state"]
                for g in api("/api/v1/rules")["data"]["groups"]
                if g["name"] == "lab.sre"
                for r in g["rules"]
                if r["name"] == "ApplicationDown"
            )

        assert state() == "inactive"
        marked = []
        try:
            for name in names:
                k(
                    "exec",
                    name,
                    "--",
                    "python",
                    "-c",
                    "open('/tmp/unready','x').close()",
                    ns=APP,
                )
                marked.append(name)
            for phase in ["pending", "firing"]:
                wait(lambda: state() == phase, 110, 3)
                print(round(clock() - start, 2), phase)
            wait(lambda: notified("firing"), 60, 3)
        finally:
            for name in marked:
                try:
                    k(
                        "exec",
                        name,
                        "--",
                        "python",
                        "-c",
                        "from pathlib import Path; Path('/tmp/unready').unlink(missing_ok=True)",
                        ns=APP,
                    )
                except subprocess.SubprocessError:
                    print("Check readiness marker", name)
            wait(
                lambda: get("deploy", "devops-demo", ns=APP)["status"].get(
                    "readyReplicas"
                )
                == 3,
                45,
            )
            print(round(clock() - start, 2), "3 Ready", traffic(3))
        wait(lambda: state() == "inactive", 120, 3)
        print(round(clock() - start, 2), "inactive")
        wait(lambda: notified("resolved"), 100, 3)


def scale():
    metric = 'kube_horizontalpodautoscaler_status_current_replicas{namespace="devops-v2",horizontalpodautoscaler="devops-demo"}'

    def patch(old, new):
        data = [
            dict(op="test", path="/spec/minReplicas", value=old),
            dict(op="replace", path="/spec/minReplicas", value=new),
        ]
        print(
            k(
                "patch",
                "hpa",
                "devops-demo",
                "--type=json",
                "-p",
                json.dumps(data),
                ns=APP,
            )
        )

    with forward("lab-prometheus", 9090) as api:

        def observed(n):
            wait(
                lambda: list(values(api, metric).values()) == [n]
                and get("deploy", "devops-demo", ns=APP)["status"].get("readyReplicas")
                == n,
                210,
                5,
            )
            print(time.time(), n, "ready and observed")

        observed(3)
        start = time.time() - 5
        patch(3, 4)
        try:
            observed(4)
        finally:
            patch(4, 3)
        observed(3)
    with forward("monitoring-grafana", 80) as api:
        auth = grafana_auth()
        obj = api("/api/dashboards/uid/lab-hpa", headers=auth)["dashboard"]
        expr = obj["panels"][0]["targets"][0]["expr"].replace("$namespace", APP)
        series = api(
            "/api/datasources/proxy/uid/lab-prom/api/v1/query_range",
            headers=auth,
            query=expr,
            start=start,
            end=time.time(),
            step="1",
        )["data"]["result"]
        assert len(series) == 2
        for row in series:
            import itertools

            steps = [
                key
                for key, group in itertools.groupby(
                    int(float(x[1])) for x in row["values"]
                )
            ]
            print(row["metric"]["__name__"], steps)
            assert steps == [3, 4, 3]


def persist():
    name = "prometheus-lab-prometheus-0"
    prev = get("pod", name)

    def pvc(p):
        return next(
            x["persistentVolumeClaim"]["claimName"]
            for x in p["spec"]["volumes"]
            if "persistentVolumeClaim" in x
        )

    claim = pvc(prev)
    uid = get("pvc", claim)["metadata"]["uid"]
    expr = 'app_requests_total{namespace="devops-v2",route="/",method="GET",status_class="2xx"}'
    t = int(time.time()) - 30
    with forward("lab-prometheus", 9090) as api:
        baseline = values(api, expr, time=t)
        assert baseline
    print("historical", t, baseline, "PVC", uid)
    print(k("delete", "pod", name, "--timeout=100s", timeout=115))
    wait(lambda: bool(k("get", "pod", name, "--ignore-not-found", "-oname")), 60)
    print(
        k("wait", "--for=condition=Ready", "pod/" + name, "--timeout=180s", timeout=190)
    )
    cur = get("pod", name)
    print("UID", prev["metadata"]["uid"], cur["metadata"]["uid"])
    assert (
        prev["metadata"]["uid"] != cur["metadata"]["uid"]
        and get("pvc", pvc(cur))["metadata"]["uid"] == uid
    )
    with forward("lab-prometheus", 9090) as api:
        result = values(api, expr, time=t)
        print("recovered", result)
        assert baseline == result


def grafana_auth():
    data = get("secret", "lab-grafana-admin")["data"]
    credentials = b":".join(
        base64.b64decode(data["admin-" + x]) for x in ["user", "password"]
    )
    auth = {"Authorization": "Basic " + base64.b64encode(credentials).decode()}
    return auth


def dashboards():
    auth = grafana_auth()
    with (
        forward("monitoring-grafana", 80) as grafana,
        forward("lab-prometheus", 9090) as prom,
        forward("loki", 3100) as loki,
    ):
        assert grafana("/api/health")["database"] == "ok"
        for uid in ("lab-prom", "lab-loki"):
            assert (
                grafana("/api/datasources/uid/" + uid + "/health", headers=auth)[
                    "status"
                ]
                == "OK"
            )
        sources = grafana("/api/datasources", headers=auth)
        print("datasources", [(x["uid"], x["type"]) for x in sources])
        assert {"lab-prom", "lab-loki"} <= {s["uid"] for s in sources}
        for f in sorted(Path("monitoring/dashboards").glob("*.json")):
            obj = json.loads(f.read_text())
            saved = grafana("/api/dashboards/uid/" + obj["uid"], headers=auth)[
                "dashboard"
            ]
            assert saved["title"] == obj["title"]
            print(saved["title"], len(saved["panels"]))
            for p in saved["panels"]:
                expr = p["targets"][0]["expr"]
                assert expr == obj["panels"][p["id"] - 1]["targets"][0]["expr"]
                for var in obj["templating"]["list"]:
                    expr = expr.replace(
                        "$" + var["name"],
                        var["current"]["value"].replace("$__all", ".*"),
                    )
                if obj["uid"] == "lab-logs":
                    result = loki(
                        "/loki/api/v1/query_range", query=expr, since="15m", limit=30
                    )["data"]["result"]
                else:
                    result = query(prom, expr)
                    assert any(math.isfinite(float(r["value"][1])) for r in result), p[
                        "title"
                    ]
                print(p["title"], len(result))
                assert result, p["title"]


def logs():
    from urllib.error import HTTPError

    start = time.time_ns()
    hosts = traffic(6)
    try:
        http.open(
            Request(
                "http://127.0.0.1:18081/not-public", headers={"Host": "app.lab.test"}
            ),
            timeout=4,
        )
    except HTTPError as e:
        assert e.code == 404
    pod = next(iter(hosts))
    k(
        "exec",
        pod,
        "--",
        "python",
        "-c",
        """import urllib.request
try: urllib.request.urlopen('http://127.0.0.1:8080/test-log?test=redaction-check',timeout=3)
except urllib.error.HTTPError as e: assert e.code==404
else: raise AssertionError()
""",
        ns=APP,
    )
    with forward("loki", 3100) as api:
        for ns in [APP, "lab-edge"]:
            expr = (
                '{namespace="'
                + ns
                + '",job="lab-http"} | json | status="404" | severity="warn"'
            )
            if ns == APP:
                expr += ' | pod="' + pod + '"'

            def rows():
                return api(
                    "/loki/api/v1/query_range",
                    query=expr,
                    start=start,
                    end=time.time_ns(),
                    limit=10,
                )["data"]["result"]

            results = wait(rows, 65, 3)
            for item in results:
                row = json.loads(item["values"][0][1])
                assert set(row) == {"pod", "severity", "status"}
                print(ns, row)
        labels = api("/loki/api/v1/labels")["data"]
        print("indexed labels", labels)
        assert not {"pod", "status", "severity", "path", "request_id"}.intersection(
            labels
        )


checks = {
    f.__name__: f
    for f in [status, metrics, policies, alert, persist, logs, dashboards, scale]
}
if __name__ == "__main__":
    main()
