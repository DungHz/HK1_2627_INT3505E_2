"""Unit tests kiểm tra endpoints và RED metrics /metrics cho BTVN Bài 3."""

import app as btvn3_app


def test_endpoints_and_prometheus_metrics():
    client = btvn3_app.app.test_client()

    assert client.get("/health").status_code == 200
    assert client.get("/api/products").status_code == 200
    created = client.post("/api/orders", json={"product_id": 1, "qty": 2})
    assert created.status_code == 201
    order_id = created.get_json()["id"]
    assert client.get(f"/api/orders/{order_id}").status_code == 200
    assert client.post("/api/orders", json={}).status_code == 400
    assert client.get("/api/error").status_code == 500
    assert client.get("/api/slow?seconds=0.05").status_code == 200

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    text = metrics_resp.get_data(as_text=True)
    assert "btvn3_flask_api_info" in text
    assert "flask_http_request_total" in text
    assert "flask_http_request_duration_seconds_bucket" in text
    assert 'status="200"' in text
    assert 'status="201"' in text
    assert 'status="400"' in text
    assert 'status="500"' in text
