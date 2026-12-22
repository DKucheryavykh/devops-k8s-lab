"""Run inside a stage 1 Pod with the Service DNS name and three Pod IPs."""

import http.client
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from prometheus_client.parser import text_string_to_metric_families


def get(host, port, path):
    conn = http.client.HTTPConnection(host, port, timeout=4)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200, response.status
        return response.read().decode()
    finally:
        conn.close()


def snapshot(ip):
    families = text_string_to_metric_families(get(ip, 8080, "/metrics"))
    samples = [s for f in families for s in f.samples]
    result = {}
    for sample in samples:
        if sample.labels.get("route") != "/" or sample.labels.get("method") != "GET":
            continue
        if sample.name == "app_requests_total" and sample.labels["status_class"] == "2xx":
            result["counter"] = sample.value
        elif sample.name.startswith("app_request_duration_seconds_"):
            result[sample.labels.get("le", sample.name.rsplit("_", 1)[1])] = sample.value
    assert result["counter"] == result["count"] == result["+Inf"]
    return result


def load(service, ips):
    def send(_):
        return json.loads(get(service, 80, "/"))["hostname"]

    before = {ip: snapshot(ip) for ip in ips}
    previous = before
    hits = Counter()
    with ThreadPoolExecutor(max_workers=10) as pool:
        for _ in range(10):
            hits.update(pool.map(send, range(100)))
            current = {ip: snapshot(ip) for ip in ips}
            for ip in ips:
                assert all(current[ip][k] >= v for k, v in previous[ip].items())
            previous = current
    print("responses", hits)
    deltas = []
    for ip in ips:
        start, finish = before[ip], previous[ip]
        delta = {k: finish[k] - v for k, v in start.items()}
        buckets = [delta[k] for k in sorted(set(delta) - {"counter", "count", "sum"}, key=float)]
        assert buckets == sorted(buckets) and delta["sum"] > 0
        print(ip, start["counter"], "->", finish["counter"], delta)
        deltas.append(delta["counter"])
    assert len(hits) == len(ips) == 3
    assert sorted(deltas) == sorted(hits.values()) and sum(deltas) == 1000


if __name__ == "__main__":
    load(sys.argv[1], sys.argv[2:])
