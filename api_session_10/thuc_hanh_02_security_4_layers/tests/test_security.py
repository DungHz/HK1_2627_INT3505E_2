"""Automated pytest cho 4 lớp bảo vệ trong Thực hành 5.4."""

from datetime import datetime, timedelta, timezone
import jwt
import pytest

import app_secure


SECRET = "test-super-secret-key-at-least-32-bytes!!"


def make_jwt(sub="alice", secret=SECRET, ttl_seconds=300):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": sub, "exp": now + timedelta(seconds=ttl_seconds)},
        secret,
        algorithm="HS256",
    )


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "items.db"
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "memory://")
    monkeypatch.setenv("FORCE_HTTPS", "true")
    monkeypatch.setenv("TRUST_PROXY", "true")

    app = app_secure.create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_missing_env_secrets_fail_fast(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(KeyError):
        app_secure.create_app()


def test_http_redirects_to_https_and_https_sets_security_headers(client):
    # HTTP không có X-Forwarded-Proto: https -> 302 redirect sang HTTPS
    resp_http = client.get("/healthz")
    assert resp_http.status_code == 302
    assert resp_http.headers["Location"].startswith("https://")

    # HTTPS (hoặc qua reverse proxy X-Forwarded-Proto: https) -> trả đủ security headers
    token = make_jwt("alice")
    resp = client.post(
        "/items",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Forwarded-Proto": "https",
        },
        json={"name": "book"},
    )
    assert resp.status_code == 201
    assert "Strict-Transport-Security" in resp.headers
    assert "max-age=31536000" in resp.headers["Strict-Transport-Security"]
    assert resp.headers.get("Content-Security-Policy") == "default-src 'none'"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert "no-store" in resp.headers.get("Cache-Control", "")
    assert "X-RateLimit-Limit" in resp.headers


def test_jwt_negative_cases_return_401(client):
    headers = {"X-Forwarded-Proto": "https"}

    # Thiếu token
    r1 = client.post("/items", headers=headers, json={"name": "book"})
    assert r1.status_code == 401

    # Sai chữ ký
    bad_sig = make_jwt("alice", secret="wrong-secret-key-at-least-32-bytes!!")
    r2 = client.post(
        "/items",
        headers={**headers, "Authorization": f"Bearer {bad_sig}"},
        json={"name": "book"},
    )
    assert r2.status_code == 401

    # Hết hạn
    expired = make_jwt("alice", ttl_seconds=-10)
    r3 = client.post(
        "/items",
        headers={**headers, "Authorization": f"Bearer {expired}"},
        json={"name": "book"},
    )
    assert r3.status_code == 401


def test_input_validation_and_real_db_persistence(client):
    token = make_jwt("alice")
    headers = {"Authorization": f"Bearer {token}", "X-Forwarded-Proto": "https"}

    # Invalid inputs -> 400
    assert client.post("/items", headers=headers, json={"name": ""}).status_code == 400
    assert client.post("/items", headers=headers, json={"name": "a" * 65}).status_code == 400
    assert client.post("/items", headers=headers, json={"name": 12345}).status_code == 400

    # Valid inputs -> lưu vào SQLite DB với id tăng dần thật
    r1 = client.post("/items", headers=headers, json={"name": "Clean Architecture"})
    r2 = client.post("/items", headers=headers, json={"name": "SRE Book"})
    assert r1.status_code == 201 and r2.status_code == 201
    assert r2.get_json()["id"] > r1.get_json()["id"]

    # BOLA: user khác không thấy item của alice
    bob_headers = {"Authorization": f"Bearer {make_jwt('bob')}", "X-Forwarded-Proto": "https"}
    assert client.get("/items", headers=bob_headers).get_json()["items"] == []
    assert len(client.get("/items", headers=headers).get_json()["items"]) == 2


def test_sql_injection_payload_does_not_dump_rows(client):
    token = make_jwt("alice")
    headers = {"Authorization": f"Bearer {token}", "X-Forwarded-Proto": "https"}
    client.post("/items", headers=headers, json={"name": "book"})

    resp = client.get("/items/by-name?name=' OR 1=1 --", headers=headers)
    assert resp.status_code == 404

    ok = client.get("/items/by-name?name=book", headers=headers)
    assert ok.status_code == 200
    assert ok.get_json()["name"] == "book"


def test_rate_limit_returns_429_after_10_requests_per_minute(client):
    token = make_jwt("rate-test-user")
    headers = {"Authorization": f"Bearer {token}", "X-Forwarded-Proto": "https"}
    statuses = [
        client.post("/items", headers=headers, json={"name": f"item-{i}"}).status_code
        for i in range(11)
    ]
    assert statuses[:10] == [201] * 10
    assert statuses[10] == 429
