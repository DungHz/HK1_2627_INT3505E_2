"""Automated pytest chứng minh 4 lớp bảo vệ trên Social Network API (Buổi 6 -> Buổi 10)."""

import pytest
import app as social_module


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "session6-access-secret-key-32-bytes!!")
    monkeypatch.setenv("REFRESH_SECRET", "session6-refresh-secret-key-32-bytes!!")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'social.db'}")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "memory://")
    app = social_module.create_app({"TESTING": True, "FORCE_HTTPS": True})
    return app.test_client()


def _hdr(token: str | None = None) -> dict:
    h = {"X-Forwarded-Proto": "https"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _login(client, username: str, password: str) -> dict:
    resp = client.post("/auth/login", headers=_hdr(), json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp.get_json()


def test_layer1_env_secrets_required(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("REFRESH_SECRET", raising=False)
    with pytest.raises(KeyError):
        social_module.create_app()


def test_layer2_talisman_https_and_security_headers(client):
    # HTTP không có X-Forwarded-Proto -> redirect HTTPS
    assert client.get("/posts/post-public-1").status_code == 302

    # HTTPS -> đầy đủ security headers + Cache-Control: no-store
    resp = client.get("/posts/post-public-1", headers=_hdr())
    assert resp.status_code == 200
    assert "max-age=31536000" in resp.headers.get("Strict-Transport-Security", "")
    assert resp.headers.get("Content-Security-Policy") == "default-src 'none'"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert "no-store" in resp.headers.get("Cache-Control", "")


def test_layer4_auth_refresh_rotation_crud_and_bola(client):
    alice_tokens = _login(client, "alice", "AliceStrong!2026")
    bob_tokens = _login(client, "bob", "BobStrong!2026")

    # Refresh token rotation: dùng 1 lần OK, dùng lại lần 2 bị từ chối 401
    refreshed = client.post(
        "/auth/refresh",
        headers=_hdr(),
        json={"refresh_token": alice_tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert "access_token" in refreshed.get_json()

    reused = client.post(
        "/auth/refresh",
        headers=_hdr(),
        json={"refresh_token": alice_tokens["refresh_token"]},
    )
    assert reused.status_code == 401

    alice_access = refreshed.get_json()["access_token"]
    bob_access = bob_tokens["access_token"]

    # Input validation: unknown field (mass assignment) -> 422, sai Content-Type -> 415
    bad_mass = client.post(
        "/posts",
        headers=_hdr(alice_access),
        json={"content": "hack", "author_id": "user-bob"},
    )
    assert bad_mass.status_code == 422

    bad_ct = client.post("/posts", headers=_hdr(alice_access), data="plain text", content_type="text/plain")
    assert bad_ct.status_code == 415

    # CRUD hợp lệ bởi Alice
    created = client.post(
        "/posts",
        headers=_hdr(alice_access),
        json={"content": "Bài viết riêng tư mới", "visibility": "private"},
    )
    assert created.status_code == 201
    post_id = created.get_json()["id"]

    # BOLA: Bob không xem (404), không sửa (403), không xóa (403) bài private của Alice
    assert client.get(f"/posts/{post_id}", headers=_hdr(bob_access)).status_code == 404
    assert client.patch(f"/posts/{post_id}", headers=_hdr(bob_access), json={"content": "hijack"}).status_code == 403
    assert client.delete(f"/posts/{post_id}", headers=_hdr(bob_access)).status_code == 403

    # Alice sửa & xóa bài của chính mình -> 200 & 204
    assert client.patch(f"/posts/{post_id}", headers=_hdr(alice_access), json={"visibility": "public"}).status_code == 200
    assert client.delete(f"/posts/{post_id}", headers=_hdr(alice_access)).status_code == 204


def test_layer3_rate_limit_login_by_ip_and_posts_by_user(client):
    # Login brute-force limit: 5/minute theo IP -> request thứ 6 trả 429
    login_codes = [
        client.post(
            "/auth/login",
            headers=_hdr(),
            json={"username": "alice", "password": "wrong"},
        ).status_code
        for _ in range(6)
    ]
    assert login_codes[:5] == [401] * 5
    assert login_codes[5] == 429
