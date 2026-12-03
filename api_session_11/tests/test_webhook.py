"""Bộ unit/integration tests kiểm chứng thiết kế Webhook Thanh toán (câu a, b, c & Slide 34)."""

from __future__ import annotations

import json
import time
import pytest

from gateway_sender import WebhookDispatcher, compute_backoff_seconds, create_payment_event
from merchant_receiver import create_merchant_app
from webhook_security import build_webhook_headers

SECRET = "whsec_test_secret_key_for_session11"


@pytest.fixture()
def env(tmp_path):
    db_file = str(tmp_path / "merchant.db")
    app = create_merchant_app(webhook_secret=SECRET, db_path=db_file, simulate_first_n_500=0)
    app.config["TESTING"] = True
    client = app.test_client()

    def post_fn(url: str, data: bytes, headers: dict, timeout: float):
        return client.post(url, data=data, headers=headers)

    sleeps: list[float] = []
    dispatcher = WebhookDispatcher(
        secret=SECRET,
        max_attempts=4,
        base_delay=1.0,
        max_delay=16.0,
        http_post=post_fn,
        sleep_fn=sleeps.append,
    )
    return client, dispatcher, sleeps


def test_part_a_payment_paid_payload_structure():
    """Câu a: Payload payment.paid phải có đủ metadata sự kiện và dữ liệu giao dịch."""
    evt = create_payment_event(
        event_type="payment.paid",
        payment_id="pay_1001",
        order_id="ord_1001",
        amount=250000,
        currency="VND",
    )
    assert evt["id"].startswith("evt_")
    assert evt["type"] == "payment.paid"
    assert "api_version" in evt
    assert "occurred_at" in evt
    assert isinstance(evt["livemode"], bool)
    data = evt["data"]
    assert data["payment_id"] == "pay_1001"
    assert data["order_id"] == "ord_1001"
    assert data["status"] == "paid"
    assert isinstance(data["amount"], int)
    assert data["currency"] == "VND"
    assert "paid_at" in data


def test_part_b_retry_after_500_and_duplicate_delivery_is_idempotent(env):
    """Câu b & Slide 34: Lần 1 trả 500 -> sender retry thành công ở lần 2 -> nhận trùng lần 3 chỉ xử lý 1 lần."""
    client, dispatcher, sleeps = env
    client.post("/merchant/simulate-failure", json={"fail_count": 1})

    event = create_payment_event(
        event_type="payment.paid",
        payment_id="pay_2002",
        order_id="ord_2002",
        amount=500000,
        currency="VND",
        event_id="evt_unique_payment_2002",
    )

    # Lần 1 (500) -> backoff -> Lần 2 (200 processed)
    result = dispatcher.send_event("/webhooks/payments", event)
    assert result.delivered is True
    assert result.dead_lettered is False
    assert len(result.attempts) == 2
    assert result.attempts[0].status_code == 500
    assert result.attempts[1].status_code == 200
    assert result.attempts[0].delivery_id != result.attempts[1].delivery_id  # delivery_id khác nhau
    assert len(sleeps) == 1 and sleeps[0] > 0  # Có chờ backoff trước khi retry

    # Giả lập merchant nhận TRÙNG cùng sự kiện (cùng event_id) lần nữa
    dup_result = dispatcher.send_event("/webhooks/payments", event)
    assert dup_result.delivered is True
    assert dup_result.attempts[0].status_code == 200
    assert json.loads(dup_result.attempts[0].response_body)["status"] == "duplicate_ignored"

    # Kiểm tra nghiệp vụ: doanh thu chỉ cộng ĐÚNG 1 LẦN (500000, paid_count == 1)
    orders = client.get("/merchant/orders").get_json()["orders"]
    assert len(orders) == 1
    assert orders[0]["status"] == "paid"
    assert orders[0]["paid_count"] == 1
    assert orders[0]["revenue_credited"] == 500000


def test_part_b_max_attempts_exhausted_moves_event_to_dlq(env):
    """Câu b: Endpoint sập liên tục quá số lần retry -> dừng retry và đẩy sự kiện vào DLQ."""
    client, dispatcher, sleeps = env
    client.post("/merchant/simulate-failure", json={"fail_count": 10})

    event = create_payment_event(
        event_type="payment.failed",
        payment_id="pay_3003",
        order_id="ord_3003",
        amount=100000,
    )
    result = dispatcher.send_event("/webhooks/payments", event)
    assert result.delivered is False
    assert result.dead_lettered is True
    assert len(result.attempts) == 4
    assert len(sleeps) == 3  # Giữa 4 lần thử có 3 khoảng backoff tăng dần
    assert len(dispatcher.dead_letter_queue) == 1
    assert dispatcher.dead_letter_queue[0]["event_id"] == event["id"]


def test_part_c_hmac_signature_and_replay_protection(env):
    """Câu c: Chặn request sai chữ ký, bị sửa payload, thiếu header, hoặc quá cửa sổ thời gian (replay)."""
    client, _, _ = env
    event = create_payment_event(
        event_type="payment.paid",
        payment_id="pay_4004",
        order_id="ord_4004",
        amount=300000,
    )
    raw = json.dumps(event, separators=(",", ":")).encode("utf-8")

    # 1. Thiếu chữ ký -> 401
    assert client.post("/webhooks/payments", data=raw, content_type="application/json").status_code == 401

    # 2. Sai secret -> 401
    bad_headers = build_webhook_headers(secret="wrong_secret", event_id=event["id"], delivery_id="dlv_1", raw_body=raw)
    assert client.post("/webhooks/payments", data=raw, headers=bad_headers).status_code == 401

    # 3. Payload bị sửa sau khi ký (tampering) -> 401
    valid_headers = build_webhook_headers(secret=SECRET, event_id=event["id"], delivery_id="dlv_2", raw_body=raw)
    tampered = raw.replace(b"300000", b"999999")
    assert client.post("/webhooks/payments", data=tampered, headers=valid_headers).status_code == 401

    # 4. Replay attack (timestamp cũ hơn 300s) -> 401
    old_headers = build_webhook_headers(
        secret=SECRET,
        event_id=event["id"],
        delivery_id="dlv_3",
        raw_body=raw,
        timestamp=int(time.time()) - 600,
    )
    assert client.post("/webhooks/payments", data=raw, headers=old_headers).status_code == 401

    # 5. Chữ ký đúng + timestamp hợp lệ -> 200
    assert client.post("/webhooks/payments", data=raw, headers=valid_headers).status_code == 200


def test_out_of_order_event_does_not_revert_refunded_order(env):
    """Sự kiện đến sai thứ tự (payment.paid trễ sau payment.refunded) không ghi đè ngược trạng thái."""
    client, dispatcher, _ = env
    paid = create_payment_event(
        event_type="payment.paid",
        payment_id="pay_5005",
        order_id="ord_5005",
        amount=200000,
        event_id="evt_5005_paid_1",
    )
    refunded = create_payment_event(
        event_type="payment.refunded",
        payment_id="pay_5005",
        order_id="ord_5005",
        amount=200000,
        previous_status="paid",
        event_id="evt_5005_refund_1",
    )
    stale_paid = create_payment_event(
        event_type="payment.paid",
        payment_id="pay_5005",
        order_id="ord_5005",
        amount=200000,
        event_id="evt_5005_paid_late",
    )

    assert dispatcher.send_event("/webhooks/payments", paid).delivered is True
    assert dispatcher.send_event("/webhooks/payments", refunded).delivered is True

    late_res = dispatcher.send_event("/webhooks/payments", stale_paid)
    assert late_res.delivered is True
    assert json.loads(late_res.attempts[0].response_body)["status"] == "out_of_order_ignored"

    order = client.get("/merchant/orders").get_json()["orders"][0]
    assert order["status"] == "refunded"
    assert order["revenue_credited"] == 0


def test_backoff_respects_retry_after_and_exponential_growth():
    assert compute_backoff_seconds(1, base_delay=1.0, jitter_fn=lambda a, b: b) == 1.0
    assert compute_backoff_seconds(2, base_delay=1.0, jitter_fn=lambda a, b: b) == 2.0
    assert compute_backoff_seconds(3, base_delay=1.0, jitter_fn=lambda a, b: b) == 4.0
    assert compute_backoff_seconds(1, base_delay=1.0, retry_after_header="12") == 12.0
