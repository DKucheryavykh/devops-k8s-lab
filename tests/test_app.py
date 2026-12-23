import pytest
from prometheus_client import CONTENT_TYPE_LATEST
from prometheus_client.parser import text_string_to_metric_families

from app.app import app


@pytest.fixture
def client():
    return app.test_client()


def samples(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.content_type == CONTENT_TYPE_LATEST
    return [
        sample
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    ]


def total(client):
    return sum(s.value for s in samples(client) if s.name == "app_requests_total")


def test_environment(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_MESSAGE", "hello")
    response = client.get("/")
    assert response.status_code == 200
    assert response.json["service"] == "devops-k8s-lab"
    assert response.json["release"] == "B"
    assert response.json["environment"] == "test"
    assert response.json["message"] == "hello"
    assert response.json["hostname"]


def test_management_routes(client):
    def observations():
        return sum(
            s.value for s in samples(client) if s.name == "app_request_duration_seconds_count"
        )

    before = total(client)
    count = observations()
    assert client.get("/health").json == {"status": "ok"}
    assert client.get("/ready").json == {"status": "ready"}
    assert client.post("/health").status_code == 405
    assert any(s.name == "app_uptime_seconds" for s in samples(client))
    assert total(client) == before
    assert observations() == count


@pytest.mark.parametrize(
    "method,path,status,label",
    [
        ("GET", "/?id=secret", 200, "GET"),
        ("GET", "/unknown/123", 404, "GET"),
        ("POST", "/", 405, "POST"),
        ("RANDOM", "/secret", 404, "OTHER"),
    ],
)
def test_bounded_labels(client, method, path, status, label):
    before = total(client)
    assert client.open(path, method=method).status_code == status
    assert total(client) == before + 1
    expected = {
        "method": label,
        "route": "/" if status == 200 else "unmatched",
        "status_class": f"{status // 100}xx",
    }
    metrics = samples(client)
    assert any(s.name == "app_requests_total" and s.labels == expected for s in metrics)
    for sample in metrics:
        assert not ({"secret", "123", "RANDOM"} & set(sample.labels.values()))
        assert sample.labels.get("route") in {None, "/", "unmatched"}


def test_server_error(client, monkeypatch):
    def fail():
        raise RuntimeError("test failure")

    monkeypatch.setitem(app.view_functions, "index", fail)
    before = total(client)
    assert client.get("/").status_code == 500
    assert total(client) == before + 1
    assert any(s.labels.get("status_class") == "5xx" for s in samples(client))


def test_readiness_withdrawal(client, monkeypatch, tmp_path):
    marker = tmp_path / "unready"
    monkeypatch.setenv("APP_READINESS_FILE", str(marker))
    assert client.get("/ready").status_code == 200
    marker.touch()
    assert client.get("/ready").status_code == 500
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    marker.unlink()
    assert client.get("/ready").status_code == 200


def test_safe_access_event(client, capsys):
    import json

    client.get("/sensitive-url?key=private-query", headers={"Authorization": "private-header"})
    raw = capsys.readouterr().out
    data = json.loads(raw)
    assert data["status"] == 404 and data["severity"] == "warn"
    assert data["route"] == "unmatched"
    assert not any(part in raw for part in ("sensitive-url", "private-query", "private-header"))
    client.get("/metrics")
    assert not capsys.readouterr().out
