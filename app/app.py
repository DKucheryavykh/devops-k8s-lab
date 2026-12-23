import json
import os
import socket
import time

from flask import Flask, Response, g, jsonify, request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

app = Flask(__name__, static_folder=None)
STARTED = float(os.environ.get("APP_MASTER_STARTED", time.monotonic()))
MULTIPROCESS = bool(os.environ.get("PROMETHEUS_MULTIPROC_DIR"))
registry = CollectorRegistry()
requests = Counter(
    "app_requests_total",
    "User HTTP requests by method, route and status class.",
    ("method", "route", "status_class"),
    registry=registry,
)
latency = Histogram(
    "app_request_duration_seconds",
    "User request duration until Flask produces a response.",
    ("method", "route"),
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
    registry=registry,
)
# Expose a real zero before the first user request.
requests.labels("GET", "/", "2xx")
latency.labels("GET", "/")
uptime = Gauge(
    "app_uptime_seconds",
    "Seconds since application master startup.",
    multiprocess_mode="livemostrecent",
    registry=registry,
)


@app.before_request
def start_timer():
    if request.path not in {"/health", "/ready", "/metrics"}:
        g.started = time.perf_counter()


@app.after_request
def observe(response):
    if "started" in g:
        elapsed = time.perf_counter() - g.started
        method = request.method
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
            method = "OTHER"
        # A failed route match (including 405) must never expose the raw path.
        route = request.url_rule.rule if request.url_rule else "unmatched"
        status = f"{response.status_code // 100}xx"
        requests.labels(method, route, status).inc()
        latency.labels(method, route).observe(elapsed)
        # Never log headers, arguments, payloads, raw URLs or client identities.
        severity = (
            "error"
            if response.status_code >= 500
            else ("warn" if response.status_code >= 400 else "info")
        )
        print(
            json.dumps(
                {
                    "event": "http",
                    "method": method,
                    "route": route,
                    "status": response.status_code,
                    "severity": severity,
                    "duration_ms": round(elapsed * 1000, 3),
                }
            ),
            flush=True,
        )
    return response


@app.get("/")
def index():
    return jsonify(
        service="devops-k8s-lab",
        release="B",
        hostname=socket.gethostname(),
        environment=os.getenv("APP_ENV", "development"),
        message=os.getenv("APP_MESSAGE", "Hello from DevOps Kubernetes Lab!"),
    )


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.get("/ready")
def ready():
    # A local operator can withdraw this Pod without breaking liveness.
    if os.getenv("APP_READINESS_FILE") and os.path.exists(os.environ["APP_READINESS_FILE"]):
        return jsonify(status="draining"), 500
    return jsonify(status="ready")


@app.get("/metrics")
def metrics():
    uptime.set(time.monotonic() - STARTED)
    if MULTIPROCESS:
        # A fresh registry prevents double-counting the worker serving this scrape.
        output = CollectorRegistry()
        multiprocess.MultiProcessCollector(output)
    else:
        output = registry
    return Response(generate_latest(output), content_type=CONTENT_TYPE_LATEST)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
