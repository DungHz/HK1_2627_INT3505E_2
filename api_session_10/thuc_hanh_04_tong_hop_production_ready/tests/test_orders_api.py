"""Bộ kiểm thử toàn diện cho Thực hành tổng hợp (Change + Security + Monitoring)."""

from datetime import datetime, timedelta, timezone
import json
import logging
import jwt
import pytest

import app as orders_module


SECRET = "capstone-test-secret-key-at-least-32-bytes!!"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "orders.db"
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "memory://")
    monkeypatch.setenv("METRICS_SCRAPE_TOKEN", "internal-scrape-token-123")
    monkeypatch.setenv("METRICS_ALLOW_INTERNAL_ONLY", "true")
    monkeypatch.setenv("ORDERS_KILL_SWITCH", "false")
    monkeypatch.setenv("APP_VERSION", "sha-abc1234")

    application = orders_module.create_app({"TESTING": True, "FORCE_HTTPS": True})
    return application.test_client()


def _https_headers(token: str | None = None, extra: dict | None = None) -> dict:
    h = {"X-Forwarded-Proto": "https"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if extra:
        h.update(extra)
    return h


def _login(client, username: str, password: str) -> str:
    resp = client.post(
        "/api/auth/login",
        headers=_https_headers(),
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200
    return resp.get_json()["access_token"]


def test_livez_readyz_and_metrics_internal_protection(client):
    # /livez & /readyz trả 200 kèm APP_VERSION
    live = client.get("/livez", headers=_https_headers())
    assert live.status_code == 200
    assert live.get_json() == {"status": "alive", "version": "sha-abc1234"}

    ready = client.get("/readyz", headers=_https_headers())
    assert ready.status_code == 200
    assert ready.get_json()["status"] == "ready"

    # /metrics bị chặn khi đi qua public proxy không có token nội bộ
    blocked = client.get(
        "/metrics",
        headers=_https_headers(extra={"X-Public-Proxy": "1"}),
    )
    assert blocked.status_code == 403

    # /metrics cho phép Prometheus nội bộ có token scrape
    allowed = client.get(
        "/metrics",
        headers=_https_headers(extra={"X-Metrics-Token": "internal-scrape-token-123"}),
    )
    assert allowed.status_code == 200
    assert "orders_api_info" in allowed.get_data(as_text=True)


def test_jwt_negative_cases_and_security_headers(client):
    # Thiếu token
    r_missing = client.post(
        "/api/orders",
        headers=_https_headers(),
        json={"item_name": "Keyboard", "quantity": 1, "unit_price_cents": 50000},
    )
    assert r_missing.status_code == 401
    assert "Strict-Transport-Security" in r_missing.headers
    assert r_missing.headers["X-Content-Type-Options"] == "nosniff"
    assert r_missing.headers["X-Frame-Options"] == "DENY"
    assert "no-store" in r_missing.headers["Cache-Control"]

    # Token hết hạn
    expired = jwt.encode(
        {"sub": "usr-alice", "role": "customer", "exp": datetime.now(timezone.utc) - timedelta(minutes=5)},
        SECRET,
        algorithm="HS256",
    )
    assert client.get("/api/orders/1", headers=_https_headers(expired)).status_code == 401

    # Token sai chữ ký
    bad_sig = jwt.encode(
        {"sub": "usr-alice", "role": "customer", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "wrong-secret-key-at-least-32-bytes!!",
        algorithm="HS256",
    )
    assert client.get("/api/orders/1", headers=_https_headers(bad_sig)).status_code == 401


def test_orders_crud_bola_mass_assignment_and_admin_role(client):
    alice_token = _login(client, "alice", "AlicePass#2026")
    bob_token = _login(client, "bob", "BobPass#2026")
    admin_token = _login(client, "admin", "AdminPass#2026")

    # Mass assignment (thử chèn owner_id giả) -> 400 validation_error
    bad_create = client.post(
        "/api/orders",
        headers=_https_headers(alice_token),
        json={"item_name": "Mouse", "quantity": 1, "unit_price_cents": 20000, "owner_id": "usr-bob"},
    )
    assert bad_create.status_code == 400

    # Alice tạo đơn hàng hợp lệ
    created = client.post(
        "/api/orders",
        headers=_https_headers(alice_token),
        json={"item_name": "Mechanical Keyboard", "quantity": 2, "unit_price_cents": 150000},
    )
    assert created.status_code == 201
    order_id = created.get_json()["id"]
    assert created.get_json()["total_cents"] == 300000

    # BOLA: Bob KHÔNG xem và KHÔNG sửa được đơn hàng của Alice
    assert client.get(f"/api/orders/{order_id}", headers=_https_headers(bob_token)).status_code == 403
    assert client.patch(
        f"/api/orders/{order_id}",
        headers=_https_headers(bob_token),
        json={"quantity": 10},
    ).status_code == 403

    # Alice không thể tự confirm đơn (Function-level AuthZ - OWASP API5)
    assert client.patch(
        f"/api/orders/{order_id}",
        headers=_https_headers(alice_token),
        json={"status": "confirmed"},
    ).status_code == 403

    # Alice sửa quantity hợp lệ
    patched = client.patch(
        f"/api/orders/{order_id}",
        headers=_https_headers(alice_token),
        json={"quantity": 3, "note": "Giao giờ hành chính"},
    )
    assert patched.status_code == 200
    assert patched.get_json()["quantity"] == 3

    # Admin được quyền confirm đơn
    confirmed = client.patch(
        f"/api/orders/{order_id}",
        headers=_https_headers(admin_token),
        json={"status": "confirmed"},
    )
    assert confirmed.status_code == 200
    assert confirmed.get_json()["status"] == "confirmed"


def test_login_ip_rate_limit(client):
    # Login limit 5/minute theo IP
    codes = [
        client.post(
            "/api/auth/login",
            headers=_https_headers(),
            json={"username": "alice", "password": "wrong-password"},
        ).status_code
        for _ in range(6)
    ]
    assert codes[:5] == [401] * 5
    assert codes[5] == 429


def test_kill_switch_pauses_mutations_immediately(client, monkeypatch):
    alice_token = _login(client, "alice", "AlicePass#2026")
    monkeypatch.setenv("ORDERS_KILL_SWITCH", "true")

    resp = client.post(
        "/api/orders",
        headers=_https_headers(alice_token),
        json={"item_name": "SSD", "quantity": 1, "unit_price_cents": 90000},
    )
    assert resp.status_code == 503
    assert "kill switch" in resp.get_json()["error"]


def test_structured_json_log_has_correlation_ids_and_no_pii(client, caplog):
    token = _login(client, "alice", "AlicePass#2026")
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"

    logger = logging.getLogger("orders_api")
    records = []

    class CaptureHandler(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    handler = CaptureHandler()
    handler.setFormatter(logger.handlers[0].formatter)
    logger.addHandler(handler)
    try:
        resp = client.post(
            "/api/orders",
            headers=_https_headers(
                token,
                extra={
                    "X-Request-ID": "req-demo-999",
                    "traceparent": f"00-{trace_id}-00f067aa0ba902b7-01",
                },
            ),
            json={"item_name": "Monitor", "quantity": 1, "unit_price_cents": 250000},
        )
        assert resp.status_code == 201
        assert resp.headers["X-Request-ID"] == "req-demo-999"
        assert resp.headers["X-Trace-ID"] == trace_id
    finally:
        logger.removeHandler(handler)

    assert records
    last_log = json.loads(records[-1])
    assert last_log["request_id"] == "req-demo-999"
    assert last_log["trace_id"] == trace_id
    assert last_log["user_id"] == "usr-alice"
    # Đảm bảo không leak token hay mật khẩu vào log
    assert token not in records[-1]
    assert "AlicePass#2026" not in records[-1]
