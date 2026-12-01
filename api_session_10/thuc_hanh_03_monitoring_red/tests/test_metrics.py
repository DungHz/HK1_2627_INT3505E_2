"""Kiểm thử RED metrics xuất ra tại /metrics cho Thực hành 6.2."""

import app as metrics_app


def test_orders_health_and_red_metrics_exposed():
    client = metrics_app.app.test_client()

    assert client.get("/health").status_code == 200
    assert client.post("/orders", json={}).status_code == 201
    assert client.post("/orders", json={"simulate_error": True}).status_code == 500

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.get_data(as_text=True)

    # Kiểm tra các RED metrics cốt lõi theo Slide 18
    assert "flask_http_request_duration_seconds_bucket" in body
    assert "flask_http_request_duration_seconds_sum" in body
    assert "flask_http_request_duration_seconds_count" in body
    assert "flask_http_request_total" in body
    assert 'status="201"' in body
    assert 'status="500"' in body
