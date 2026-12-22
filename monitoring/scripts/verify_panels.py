"""Verify the changed panels through Grafana and replay duplicate KSM series."""

import json
import re
import time
from pathlib import Path

import check


def verify(api, auth):
    def query(expr):
        return api(
            "/api/datasources/proxy/uid/lab-prom/api/v1/query", headers=auth, query=expr, time=now
        )["data"]["result"]

    def numbers(expr):
        return sorted(float(row["value"][1]) for row in query(expr))

    def duplicate(match):
        selector = match.group()
        return (
            "("
            + selector
            + " or label_replace("
            + selector
            + ', "fixture", "second", "instance", ".*"))'
        )

    now = int(time.time())
    for slug in ("kubernetes", "red", "hpa"):
        doc = json.loads(
            (Path(__file__).resolve().parents[1] / "dashboards" / (slug + ".json")).read_text()
        )
        live = api("/api/dashboards/uid/" + doc["uid"], headers=auth)["dashboard"]
        assert len(live["panels"]) == len(doc["panels"])
        for expected, panel in zip(doc["panels"], live["panels"], strict=True):
            assert expected["title"] == panel["title"]
            fields = panel["fieldConfig"]["defaults"]
            for key, value in expected["fieldConfig"]["defaults"].items():
                assert fields[key] == value
            expr = panel["targets"][0]["expr"]
            assert expr == expected["targets"][0]["expr"]
            ns = ".*" if slug == "kubernetes" else "devops-v2"
            expr = expr.replace("$namespace", ns).replace("$pod", ".*")
            series = query(expr)
            assert series, panel["title"]
            print(panel["title"], len(series), "series")
            if panel["title"].startswith("Ready ") or slug == "hpa":
                replay = re.sub(r'kube_\w+\{[^}]+\}|\{__name__=~"kube_[^}]+\}', duplicate, expr)
                assert replay != expr
                assert numbers(expr) == numbers(replay)
            if panel["id"] == 1 and slug == "kubernetes":
                print(
                    "duplicate nodes before",
                    numbers(
                        re.sub(
                            r"kube_node_status_condition\{[^}]+\}",
                            duplicate,
                            'sum(kube_node_status_condition{condition="Ready",status="true"})',
                        )
                    ),
                    "after",
                    numbers(expr),
                )
                assert numbers(expr) == [3]
            if slug == "red" and panel["id"] == 2:
                for errors in (0, 5, 100):
                    values = iter((errors, 100))
                    fixture = re.sub(
                        r"sum\(rate\(app_requests_total\{[^}]+\}\[5m\]\)\)",
                        lambda _, values=values: "vector(%s)" % next(values),
                        expr,
                    )
                    assert numbers(fixture) == [errors]
                print("5xx fixtures 0/5/100 PASS", fields["min"], fields["max"], fields["unit"])
            if slug == "hpa" and panel["id"] in (3, 5):
                print(
                    [
                        (r["metric"].get("pod", r["metric"].get("__name__")), r["value"][1])
                        for r in series
                    ]
                )
                if panel["id"] == 5:
                    target = check.get("hpa", "devops-demo", ns=check.APP)["spec"]["metrics"][0][
                        "resource"
                    ]["target"]["averageUtilization"]
                    assert any(
                        "spec_target" in r["metric"]["__name__"] and float(r["value"][1]) == target
                        for r in series
                    )


if __name__ == "__main__":
    import os

    if not os.getenv("KUBECONFIG") or ":" in os.environ["KUBECONFIG"] or __debug__ is False:
        raise SystemExit("Set a dedicated kubeconfig and enable assertions")
    with check.forward("monitoring-grafana", 80) as grafana:
        verify(grafana, check.grafana_auth())
    print("PASS panels")
