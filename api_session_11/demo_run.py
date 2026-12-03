"""Demo tự chạy mô phỏng đầy đủ 5 kịch bản Webhook Thanh toán (Slide 33 & Slide 34).

Chạy trực tiếp:
    python demo_run.py
"""

from __future__ import annotations

import json
import os
import tempfile
import time

from gateway_sender import WebhookDispatcher, create_payment_event
from merchant_receiver import create_merchant_app
from webhook_security import build_webhook_headers

SECRET = "whsec_demo_payment_secret_2026"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "demo_merchant.db")
        app = create_merchant_app(
            webhook_secret=SECRET,
            db_path=db_path,
            simulate_first_n_500=1,  # Lần gửi đầu trả 500 như Slide 34
        )
        client = app.test_client()

        def flask_post(url: str, data: bytes, headers: dict, timeout: float):
            return client.post(url, data=data, headers=headers)

        dispatcher = WebhookDispatcher(
            secret=SECRET,
            max_attempts=4,
            base_delay=0.2,
            max_delay=2.0,
            http_post=flask_post,
            sleep_fn=lambda sec: print(f"    -> [backoff] Chờ {sec}s trước khi retry..."),
        )

        # --- Kịch bản 1: Merchant sập ở lần 1 (500), Sender retry & lần 2 thành công (200) ---
        print("=== [1] Sự kiện payment.paid — Lần đầu receiver trả 500, sender retry ===")
        paid_event = create_payment_event(
            event_type="payment.paid",
            payment_id="pay_9f8a7b6c5d4e",
            order_id="ord_20261202_0042",
            amount=250000,
            currency="VND",
            event_id="evt_01JDX9K2M8P4Q7R5S6T8V0W1XY",
            occurred_at="2026-12-02T08:15:30Z",
        )
        res1 = dispatcher.send_event("/webhooks/payments", paid_event)
        for att in res1.attempts:
            print(f"  Attempt #{att.attempt} (delivery={att.delivery_id}): HTTP {att.status_code} | body={att.response_body.strip()}")
        print(f"  => Kết quả giao: delivered={res1.delivered}, dead_lettered={res1.dead_lettered}")

        # --- Kịch bản 2: Merchant nhận TRÙNG cùng event_id lần 2 (at-least-once duplicate) ---
        print("\n=== [2] Gửi trùng cùng event_id lần 2 (chống cộng tiền 2 lần) ===")
        res_dup = dispatcher.send_event("/webhooks/payments", paid_event)
        for att in res_dup.attempts:
            print(f"  Attempt #{att.attempt} (delivery={att.delivery_id}): HTTP {att.status_code} | body={att.response_body.strip()}")
        orders = client.get("/merchant/orders").get_json()["orders"]
        print(f"  => Trạng thái đơn hàng sau khi nhận trùng: {json.dumps(orders, ensure_ascii=False)}")

        # --- Kịch bản 3: Giả mạo chữ ký HMAC -> bị từ chối 401 (và sender KHÔNG retry mù quáng) ---
        print("\n=== [3] Request sai chữ ký HMAC -> 401 Unauthorized (không retry 401) ===")
        bad_dispatcher = WebhookDispatcher(
            secret="whsec_WRONG_SECRET",
            max_attempts=4,
            http_post=flask_post,
            sleep_fn=lambda _: None,
        )
        res_bad_sig = bad_dispatcher.send_event("/webhooks/payments", paid_event)
        print(f"  Attempts={len(res_bad_sig.attempts)} (dừng ngay không retry 401), HTTP={res_bad_sig.attempts[0].status_code}, DLQ={len(bad_dispatcher.dead_letter_queue)}")

        # --- Kịch bản 4: Replay attack (timestamp cũ 10 phút) -> bị từ chối 401 ---
        print("\n=== [4] Replay attack với X-Webhook-Timestamp cũ 600 giây -> 401 ===")
        raw = json.dumps(paid_event, separators=(",", ":")).encode("utf-8")
        stale_headers = build_webhook_headers(
            secret=SECRET,
            event_id=paid_event["id"],
            delivery_id="dlv_replay_test",
            raw_body=raw,
            timestamp=int(time.time()) - 600,
        )
        resp_replay = client.post("/webhooks/payments", data=raw, headers=stale_headers)
        print(f"  HTTP {resp_replay.status_code} | body={resp_replay.get_data(as_text=True).strip()}")

        # --- Kịch bản 5: Hoàn tiền (paid -> refunded), sau đó nhận một payment.paid mới đến trễ ---
        print("\n=== [5] Chuyển trạng thái paid -> refunded & chặn sự kiện đến sai thứ tự ===")
        refund_event = create_payment_event(
            event_type="payment.refunded",
            payment_id="pay_9f8a7b6c5d4e",
            order_id="ord_20261202_0042",
            amount=250000,
            currency="VND",
            previous_status="paid",
            event_id="evt_01JDX9R4Z9Y8X7W6V5U4T3S2RP",
            occurred_at="2026-12-02T09:05:00Z",
        )
        res_refund = dispatcher.send_event("/webhooks/payments", refund_event)
        print(f"  Refund event: HTTP {res_refund.attempts[0].status_code} | {res_refund.attempts[0].response_body.strip()}")

        late_paid_event = create_payment_event(
            event_type="payment.paid",
            payment_id="pay_9f8a7b6c5d4e",
            order_id="ord_20261202_0042",
            amount=250000,
            currency="VND",
            event_id="evt_01JDX9LATE_OUT_OF_ORDER_99",
            occurred_at="2026-12-02T08:16:00Z",
        )
        res_late = dispatcher.send_event("/webhooks/payments", late_paid_event)
        print(f"  Late payment.paid: HTTP {res_late.attempts[0].status_code} | {res_late.attempts[0].response_body.strip()}")
        final_orders = client.get("/merchant/orders").get_json()["orders"]
        print(f"  => Trạng thái cuối cùng của đơn hàng: {json.dumps(final_orders, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
