"""Unit & smoke tests cho Thực hành 4.1."""

import app as flask_app_module


def test_healthz_returns_200():
    client = flask_app_module.app.test_client()
    resp = client.get("/healthz")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert "version" in data


def test_readyz_returns_200_when_healthy(monkeypatch):
    monkeypatch.delenv("SIMULATE_NOT_READY", raising=False)
    client = flask_app_module.app.test_client()
    resp = client.get("/readyz")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ready"
    assert data["checks"]["dependency"] == "ok"


def test_readyz_returns_503_when_dependency_fails(monkeypatch):
    monkeypatch.setenv("SIMULATE_NOT_READY", "1")
    client = flask_app_module.app.test_client()
    resp = client.get("/readyz")
    assert resp.status_code == 503
    data = resp.get_json()
    assert data["status"] == "not_ready"


def test_info_and_items_smoke():
    client = flask_app_module.app.test_client()
    info = client.get("/api/info")
    assert info.status_code == 200
    assert "service" in info.get_json()

    items = client.get("/api/items")
    assert items.status_code == 200
    assert len(items.get_json()["items"]) >= 2
