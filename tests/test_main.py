import json

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(autouse=True)
def clean_store():
    main.tasks.clear()
    main.next_id = 1
    yield


client = TestClient(main.app)


def test_root_and_health():
    assert client.get("/").json()["service"] == "task-api"
    assert client.get("/health").json() == {"status": "ok"}


def test_create_and_read_task():
    r = client.post("/tasks", json={"title": "Write Dockerfile"})
    assert r.status_code == 201
    assert r.json() == {"id": 1, "title": "Write Dockerfile", "done": False}
    assert client.get("/tasks/1").json()["title"] == "Write Dockerfile"


def test_list_and_filter_tasks():
    client.post("/tasks", json={"title": "a"})
    client.post("/tasks", json={"title": "b", "done": True})
    assert len(client.get("/tasks").json()) == 2
    done = client.get("/tasks", params={"done": True}).json()
    assert [t["title"] for t in done] == ["b"]


def test_update_task():
    client.post("/tasks", json={"title": "a"})
    r = client.put("/tasks/1", json={"title": "a", "done": True})
    assert r.status_code == 200 and r.json()["done"] is True


def test_delete_task():
    client.post("/tasks", json={"title": "a"})
    assert client.delete("/tasks/1").status_code == 204
    assert client.get("/tasks/1").status_code == 404


def test_missing_task_returns_404():
    assert client.get("/tasks/42").status_code == 404
    assert client.put("/tasks/42", json={"title": "x"}).status_code == 404
    assert client.delete("/tasks/42").status_code == 404


@pytest.mark.parametrize("body", [{}, {"title": ""}, {"title": "x" * 201}])
def test_invalid_body_returns_422(body):
    assert client.post("/tasks", json=body).status_code == 422


def test_metrics_endpoint_counts_requests():
    client.get("/health")
    text = client.get("/metrics").text
    assert 'http_requests_total{method="GET",path="/health",status="200"}' in text
    assert "http_request_duration_seconds_bucket" in text
    assert "tasks_total" in text


def test_request_id_and_security_headers():
    r = client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    bad = client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert bad.headers["X-Request-ID"] != "bad id with spaces"


def test_logs_are_json(monkeypatch):
    lines = []
    monkeypatch.setattr(main.handler, "emit", lambda record: lines.append(main.handler.format(record)))
    client.get("/tasks/99")
    entry = json.loads(lines[-1])
    assert entry["msg"] == "request" and entry["path"] == "/tasks/99"
    assert entry["status"] == 404 and entry["level"] == "WARNING"
    assert "duration_ms" in entry and "request_id" in entry
