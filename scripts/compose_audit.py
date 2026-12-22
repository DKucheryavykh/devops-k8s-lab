"""Linux / Docker Compose v2+ runtime checks. Only touches a new random project."""

import http.client
import json
import math
import os
import secrets
import socket
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "lab-check-" + secrets.token_hex(5)
NETWORK = PROJECT + "_backend"
ENV = {**os.environ, "COMPOSE_PROJECT_NAME": PROJECT}
PORTS = {}
clock = time.monotonic


def docker(*args, timeout=45):
    return subprocess.check_output(
        ["docker", *args], cwd=ROOT, env=ENV, text=True, timeout=timeout
    ).strip()


def compose(*args, timeout=90):
    return docker("compose", "-p", PROJECT, "-f", "docker-compose.yml", *args, timeout=timeout)


def containers(service=None):
    ids = compose("ps", "-q", *([service] if service else [])).split()
    return json.loads(docker("inspect", *ids)) if ids else []


def backends():
    return {c["Config"]["Hostname"]: c for c in containers("app")}


def ip(c):
    return c["NetworkSettings"]["Networks"][NETWORK]["IPAddress"]


def request(proxy, path="/", method="GET"):
    conn = http.client.HTTPConnection("127.0.0.1", PORTS[proxy], timeout=4)
    start = clock()
    try:
        conn.request(method, path)
        response = conn.getresponse()
        body = response.read()
        hostname = None
        if path == "/" and response.status == 200:
            hostname = json.loads(body)["hostname"]
        return response.status, hostname, (clock() - start) * 1000
    except (OSError, http.client.HTTPException, ValueError, KeyError) as exc:
        return type(exc).__name__, None, (clock() - start) * 1000
    finally:
        conn.close()


def summary(label, rows):
    times = sorted(r[2] for r in rows)
    quantiles = [round(times[math.ceil(q * len(times)) - 1], 3) for q in (0.50, 0.95, 0.99)]
    hits = Counter(r[1] for r in rows if r[1])
    print(
        label,
        "n",
        len(rows),
        "statuses",
        dict(Counter(r[0] for r in rows)),
        "hosts",
        dict(hits),
        "p50/p95/p99_ms",
        quantiles,
        flush=True,
    )
    return hits


def counters():
    result = {}
    for host, item in backends().items():
        value = docker(
            "exec",
            item["Id"],
            "python",
            "-c",
            """
from urllib.request import urlopen
from prometheus_client.parser import text_string_to_metric_families
text = urlopen('http://127.0.0.1:8080/metrics', timeout=3).read().decode()
metrics = [s for f in text_string_to_metric_families(text) for s in f.samples]
print(int(sum(s.value for s in metrics if s.name == 'app_requests_total'
    and s.labels == {'method':'GET', 'route':'/', 'status_class':'2xx'})))
""",
        )
        result[host] = int(value)
    return result


def stats():
    csv = compose("exec", "-T", "haproxy", "wget", "-qO-", "http://127.0.0.1:8404/stats;csv")
    return [
        line.split(",")[1]
        for line in csv.splitlines()
        if line.startswith("app_backend,app") and line.split(",")[17] == "UP"
    ]


def resources():
    return docker(
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}} {{.CPUPerc}} {{.MemUsage}}",
        *compose("ps", "-q").split(),
    )


def security():
    items = containers()
    assert len(items) == 5
    assert docker("network", "inspect", NETWORK, "--format", "{{.Internal}}") == "true"
    for item in items:
        config, runtime = item["Config"], item["HostConfig"]
        service = config["Labels"]["com.docker.compose.service"]
        ports = item["NetworkSettings"]["Ports"]
        status = docker(
            "exec", item["Id"], "grep", "-E", "^(Uid:|Gid:|CapEff:|NoNewPrivs:)", "/proc/1/status"
        )
        print(
            item["Name"],
            "healthy",
            item["State"]["Health"]["Status"],
            "ports",
            ports,
            "CPU",
            runtime["NanoCpus"],
            "bytes",
            runtime["Memory"],
            "pids",
            runtime["PidsLimit"],
            "tmpfs",
            runtime.get("Tmpfs"),
            "grace",
            config.get("StopTimeout"),
            "restart",
            runtime["RestartPolicy"]["Name"],
            "readonly",
            runtime["ReadonlyRootfs"],
            "drop",
            runtime["CapDrop"],
            status,
        )
        fields = {line.split()[0]: line.split()[1] for line in status.splitlines()}
        assert item["State"]["Health"]["Status"] == "healthy"
        assert fields["Uid:"] != "0" and fields["NoNewPrivs:"] == "1"
        assert int(fields["CapEff:"], 16) == 0
        assert runtime["ReadonlyRootfs"] and runtime["CapDrop"] == ["ALL"]
        assert runtime["Memory"] == (192 if service == "app" else 128) * 1024**2
        assert runtime["NanoCpus"] == 500000000 and runtime["PidsLimit"] == 64
        bindings = [p for values in ports.values() for p in values or []]
        if service == "app":
            assert not bindings and set(item["NetworkSettings"]["Networks"]) == {NETWORK}
            assert "/tmp" in runtime["Tmpfs"] and config["User"] == "10001:10001"
        else:
            assert bindings == [{"HostIp": "127.0.0.1", "HostPort": str(PORTS[service])}]
    # /stats is a backend path on the public listener, never the HAProxy UI.
    assert request("haproxy", "/stats")[0] == 404
    compose(
        "exec",
        "-T",
        "app",
        "python",
        "-c",
        "import socket; s=socket.socket(); s.settimeout(2); "
        "assert s.connect_ex(('haproxy',8404)) != 0",
    )
    print("Stats via container loopback only, no secret. Active:", stats())


def cpu_usage():
    # cgroup v2 cumulative CPU time includes health checks and exec overhead.
    def read(item):
        stats = docker("exec", item["Id"], "cat", "/sys/fs/cgroup/cpu.stat")
        return item["Name"], int(dict(line.split() for line in stats.splitlines())["usage_usec"])

    items = containers()
    with ThreadPoolExecutor(max_workers=len(items)) as pool:
        return dict(pool.map(read, items))


def baseline(proxy):
    before = counters()
    cpu = cpu_usage()
    with ThreadPoolExecutor(max_workers=10) as pool:
        sample = pool.submit(resources)
        start = clock()
        rows = list(pool.map(lambda _: request(proxy), range(1000)))
        duration = clock() - start
        print(
            "batch_s",
            round(duration, 3),
            "cgroup CPU delta ms",
            {k: round((v - cpu[k]) / 1000, 3) for k, v in cpu_usage().items()},
        )
        print(proxy, "docker stats snapshot", sample.result())
    hits = summary(proxy, rows)
    delta = Counter(counters())
    delta.subtract(before)
    print("raw counter delta", dict(delta))
    assert len(hits) == 3 and sum(hits.values()) == 1000 and hits == delta


def scale(n):
    compose(
        "up",
        "-d",
        "--no-build",
        "--pull",
        "never",
        "--scale",
        f"app={n}",
        "--wait",
        "--wait-timeout",
        "45",
        "app",
    )


def transition(name, action, count):
    """Keep new connections flowing before, during and after a topology change."""
    samples = {p: [] for p in PORTS}
    stop = threading.Event()

    def traffic(proxy):
        while not stop.is_set():
            start = clock()
            result = request(proxy)
            samples[proxy].append((start, clock(), result))
            stop.wait(0.035)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(traffic, p) for p in PORTS]
        try:
            time.sleep(1)
            t0 = clock()
            action()
            done = clock()
            expected = set(backends())
            assert len(expected) == count, expected
            # Allow several DNS and health check intervals, including negative answers.
            time.sleep(9)
        finally:
            stop.set()
            for future in futures:
                future.result()
    print(
        name, "command_s", round(done - t0, 3), "expected", sorted(expected), "HAProxy UP", stats()
    )
    for proxy, events in samples.items():
        summary(name + "/" + proxy, [r for _, _, r in events])
        errors = [(round(t - t0, 3), r[0]) for t, _, r in events if r[0] != 200]
        first = {}
        for start, end, result in events:
            if start >= t0 and result[1] in expected:
                first.setdefault(result[1], round(end - t0, 3))
        failures = [i for i, (_, _, r) in enumerate(events) if r[0] != 200]
        if failures and failures[-1] + 1 < len(events):
            first_fail, last_fail = failures[0], failures[-1]
            print(
                "first failure to sustained success_s",
                round(events[last_fail + 1][1] - events[first_fail][0], 3),
            )
        print(
            "first responses from expected hosts (s)",
            first,
            "first/last error (s,status)",
            errors[:1],
            errors[-1:],
        )
        end = events[-1][1]
        stable = [r for t, _, r in events if t >= end - 3]
        assert stable
        if count:
            assert {r[1] for r in stable} == expected and all(r[0] == 200 for r in stable)
        else:
            assert all(r[0] in (502, 503, 504) for r in stable)
            print("backend unavailable", proxy, "stable status", Counter(r[0] for r in stable))
        health = request(proxy, "/" + proxy + "-health")[0]
        print("proxy health", proxy, health, flush=True)
        assert health == 200
    assert len(stats()) == count
    print("proxy state", {p: request(p, "/" + p + "-health")[0] for p in PORTS})


def exercise():
    security()
    proxies = {p: compose("ps", "-q", p) for p in PORTS}
    print("idle", resources())
    for proxy in PORTS:
        assert request(proxy, method="POST")[0] == 405
        baseline(proxy)
        print(compose("logs", "--tail", "3", proxy))

    victim, client, _ = list(backends().values())
    target = victim["Id"]
    old = ip(victim)

    def shutdown():
        # Finish a partially sent request after Gunicorn receives SIGTERM.
        code = """
import socket,sys,time
s=socket.create_connection((sys.argv[1],8080),timeout=6)
s.sendall(b'GET /ready HTTP/1.1\\r\\nHost: app\\r\\nConnection: close\\r\\n')
print('connected',flush=True)
time.sleep(1)
s.sendall(b'\\r\\n')
print(s.recv(256).splitlines()[0])
"""
        proc = subprocess.Popen(
            ["docker", "exec", client["Id"], "python", "-c", code, old],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            import select

            assert select.select([proc.stdout], [], [], 10)[0]
            assert proc.stdout.readline().strip() == "connected"
            time.sleep(0.2)
            docker("stop", target)
            result = proc.communicate(timeout=8)[0]
            exit_code = docker("inspect", "-f", "{{.State.ExitCode}}", target)
            print("graceful request", result.strip(), "exit", exit_code)
            assert "200 OK" in result and exit_code == "0"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    transition("stop-one", shutdown, 2)
    transition("start-one", lambda: docker("start", target), 3)

    old = ip(backends()[victim["Config"]["Hostname"]])

    def replace():
        docker("stop", target)
        docker("rm", target)
        # Reserve a network slot while Compose replaces the removed container.
        holder = docker(
            "run",
            "-d",
            "--rm",
            "--network",
            NETWORK,
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--entrypoint",
            "sleep",
            victim["Config"]["Image"],
            "90",
        )
        try:
            scale(3)
            new = set(ip(c) for c in backends().values())
            print("recreate old IP", old, "new IPs", sorted(new))
            assert old not in new and victim["Config"]["Hostname"] not in backends()
        finally:
            docker("stop", "-t", "1", holder)

    transition("new-ip", replace, 3)
    transition("scale-five", lambda: scale(5), 5)
    transition("scale-three", lambda: scale(3), 3)
    transition("stop-all", lambda: compose("stop", "app"), 0)
    transition("restore", lambda: compose("start", "app"), 3)
    assert proxies == {p: compose("ps", "-q", p) for p in PORTS}
    print("unchanged proxies", proxies)
    print("final", resources())


def main():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    # Choose two unused loopback ports, independent of any running lab.
    with socket.socket() as a, socket.socket() as b:
        for service, sock in (("nginx", a), ("haproxy", b)):
            sock.bind(("127.0.0.1", 0))
            PORTS[service] = sock.getsockname()[1]
            ENV[service.upper() + "_PORT"] = str(PORTS[service])
    print(PROJECT, PORTS, flush=True)
    compose("config", "-q")
    assert not compose("ps", "-aq")
    try:
        compose("run", "-T", "--rm", "--no-deps", "--entrypoint", "nginx", "nginx", "-t")
        compose(
            "run",
            "-T",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "haproxy",
            "haproxy",
            "-c",
            "-f",
            "/usr/local/etc/haproxy/haproxy.cfg",
        )
        start = clock()
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "60", timeout=240)
        print("startup_s", round(clock() - start, 3))
        time.sleep(3)
        exercise()
        print("PASS")
    finally:
        try:
            print(compose("logs", "--tail", "6", "nginx", "haproxy"))
        finally:
            compose("down", "--timeout", "30")


if __name__ == "__main__":
    main()
