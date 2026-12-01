"""Unit tests cho BTVN Bài 1 — Flask Tasks API."""

import pytest
from app import create_app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "deadbeef1234")
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_healthz_and_readyz(client):
    h = client.get("/healthz")
    assert h.status_code == 200
    assert h.get_json() == {"status": "ok", "version": "deadbeef1234"}

    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ready"


def test_tasks_crud_flow(client):
    assert len(client.get("/api/tasks").get_json()["tasks"]) == 2

    bad = client.post("/api/tasks", json={"title": ""})
    assert bad.status_code == 400

    created = client.post("/api/tasks", json={"title": "Push image to GHCR"})
    assert created.status_code == 201
    task_id = created.get_json()["id"]

    fetched = client.get(f"/api/tasks/{task_id}")
    assert fetched.status_code == 200
    assert fetched.get_json()["done"] is False

    updated = client.patch(f"/api/tasks/{task_id}", json={"done": True})
    assert updated.status_code == 200
    assert updated.get_json()["done"] is True

    deleted = client.delete(f"/api/tasks/{task_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/tasks/{task_id}").status_code == 404
