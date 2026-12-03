"""Merchant Webhook Receiver (Flask + SQLite) minh họa đầy đủ câu a, b, c và Slide 34.

Tính năng:
  1. Xác thực chữ ký HMAC-SHA256 (X-Webhook-Signature) + chống Replay Attack (X-Webhook-Timestamp).
  2. Chống xử lý trùng (Idempotency) nguyên tử bằng UNIQUE/PRIMARY KEY(event_id) trong cùng DB transaction:
     nhận cùng event_id 2 lần -> bỏ qua nghiệp vụ, trả 200 OK để sender dừng retry.
  3. Bảo vệ thứ tự trạng thái (Out-of-order guard): không cho sự kiện đến trễ ghi đè ngược
     (ví dụ: payment.paid đến sau khi đã payment.refunded).
  4. Hỗ trợ giả lập lỗi 500 ở N lần gửi đầu (SIMULATE_FIRST_N_500) để quan sát retry của sender.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import sqlite3

from flask import Flask, jsonify, request

from webhook_security import DEFAULT_TOLERANCE_SECONDS, verify_webhook_signature

VALID_EVENT_TYPES = {
    "payment.paid": "paid",
    "payment.failed": "failed",
    "payment.refunded": "refunded",
}

# Máy trạng thái hợp lệ cho giao dịch thanh toán (chống sự kiện đến sai thứ tự)
ALLOWED_TRANSITIONS = {
    "pending": {"paid", "failed"},
    "paid": {"refunded"},
    "failed": set(),
    "refunded": set(),
}


def _init_db(db_path: str) -> None:
    if db_path != ":memory:":
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payment_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                delivery_id TEXT,
                occurred_at TEXT NOT NULL,
                outcome TEXT NOT NULL,
                received_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS merchant_orders (
                order_id TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                status TEXT NOT NULL,
                paid_count INTEGER NOT NULL DEFAULT 0,
                revenue_credited INTEGER NOT NULL DEFAULT 0,
                last_event_occurred_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.commit()


def create_merchant_app(
    *,
    webhook_secret: str | None = None,
    db_path: str | None = None,
    simulate_first_n_500: int = 0,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> Flask:
    app = Flask(__name__)

    secret = webhook_secret or os.environ.get("WEBHOOK_SECRET", "whsec_demo_payment_secret_2026")
    resolved_db = db_path or os.environ.get("MERCHANT_DB_PATH", "instance/merchant_webhook.db")
    _init_db(resolved_db)

    state = {
        "remaining_500s": int(os.environ.get("SIMULATE_FIRST_N_500", str(simulate_first_n_500))),
        "total_requests": 0,
    }

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok"), 200

    @app.post("/merchant/simulate-failure")
    def configure_failure():
        """Cấu hình số lần trả 500 liên tiếp tiếp theo để test retry (Slide 34)."""
        body = request.get_json(silent=True) or {}
        state["remaining_500s"] = max(0, int(body.get("fail_count", 1)))
        return jsonify(remaining_500s=state["remaining_500s"]), 200

    @app.get("/merchant/orders")
    def list_orders():
        with closing(sqlite3.connect(resolved_db)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM merchant_orders ORDER BY updated_at DESC").fetchall()
        return jsonify(orders=[dict(r) for r in rows]), 200

    @app.get("/merchant/events")
    def list_events():
        with closing(sqlite3.connect(resolved_db)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM processed_events ORDER BY received_at DESC").fetchall()
        return jsonify(events=[dict(r) for r in rows]), 200

    @app.post("/webhooks/payments")
    def receive_payment_webhook():
        state["total_requests"] += 1

        # Giả lập merchant endpoint bị sập/lỗi tạm thời ở N lần gọi đầu (Câu b & Slide 34)
        if state["remaining_500s"] > 0:
            state["remaining_500s"] -= 1
            return (
                jsonify(
                    error="merchant_temporarily_unavailable",
                    detail="Simulated 500 error so payment gateway will retry.",
                    remaining_simulated_500s=state["remaining_500s"],
                ),
                500,
            )

        # Bước 1: Đọc RAW body bytes trước khi parse JSON để verify HMAC chính xác
        raw_body = request.get_data(cache=True)
        is_valid, reason = verify_webhook_signature(
            secret=secret,
            timestamp_header=request.headers.get("X-Webhook-Timestamp"),
            signature_header=request.headers.get("X-Webhook-Signature"),
            raw_body=raw_body,
            tolerance_seconds=tolerance_seconds,
        )
        if not is_valid:
            return jsonify(error="unauthorized", detail=reason), 401

        # Bước 2: Parse & kiểm tra cấu trúc payload tối thiểu
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return jsonify(error="bad_request", detail="invalid JSON payload"), 400

        if not isinstance(payload, dict):
            return jsonify(error="bad_request", detail="JSON root must be an object"), 400

        event_id = payload.get("id")
        event_type = payload.get("type")
        occurred_at = payload.get("occurred_at")
        data = payload.get("data")
        header_event_id = request.headers.get("X-Webhook-Id")
        delivery_id = request.headers.get("X-Webhook-Delivery-Id", "")

        if not event_id or not isinstance(event_id, str):
            return jsonify(error="bad_request", detail="missing event id"), 400
        if header_event_id and header_event_id != event_id:
            return jsonify(error="bad_request", detail="X-Webhook-Id does not match payload.id"), 400
        if event_type not in VALID_EVENT_TYPES:
            return jsonify(error="bad_request", detail=f"unsupported event type: {event_type}"), 400
        if not isinstance(data, dict) or not all(
            k in data for k in ("payment_id", "order_id", "amount", "currency")
        ):
            return jsonify(error="bad_request", detail="missing required fields in data"), 400
        if not isinstance(occurred_at, str) or not occurred_at:
            return jsonify(error="bad_request", detail="missing occurred_at"), 400

        target_status = VALID_EVENT_TYPES[event_type]
        payment_id = str(data["payment_id"])
        order_id = str(data["order_id"])
        amount = int(data["amount"])
        currency = str(data["currency"])
        now_iso = datetime.now(timezone.utc).isoformat()

        # Bước 3: Deduplication + xử lý nghiệp vụ nguyên tử trong cùng 1 DB transaction
        with closing(sqlite3.connect(resolved_db)) as conn:
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("BEGIN IMMEDIATE")

                # Kiểm tra & ghi nhận event_id — PRIMARY KEY đảm bảo an toàn ngay cả khi 2 request đến đồng thời
                try:
                    conn.execute(
                        """
                        INSERT INTO processed_events
                            (event_id, event_type, payment_id, order_id, delivery_id, occurred_at, outcome, received_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (event_id, event_type, payment_id, order_id, delivery_id, occurred_at, "processing", now_iso),
                    )
                except sqlite3.IntegrityError:
                    conn.rollback()
                    # ĐÃ XỬ LÝ TRƯỚC ĐÓ -> Bỏ qua nghiệp vụ & trả 200 OK để cổng thanh toán dừng retry!
                    return (
                        jsonify(
                            status="duplicate_ignored",
                            event_id=event_id,
                            message="Event already processed; business logic skipped safely.",
                        ),
                        200,
                    )

                # Kiểm tra đơn hàng hiện tại & tính hợp lệ của chuyển trạng thái (chống out-of-order)
                existing = conn.execute(
                    "SELECT * FROM merchant_orders WHERE order_id = ?",
                    (order_id,),
                ).fetchone()

                if existing is None:
                    paid_count = 1 if target_status == "paid" else 0
                    revenue_credited = amount if target_status == "paid" else 0
                    conn.execute(
                        """
                        INSERT INTO merchant_orders
                            (order_id, payment_id, amount, currency, status, paid_count, revenue_credited, last_event_occurred_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            order_id,
                            payment_id,
                            amount,
                            currency,
                            target_status,
                            paid_count,
                            revenue_credited,
                            occurred_at,
                            now_iso,
                        ),
                    )
                    outcome = f"applied:{target_status}"
                else:
                    current_status = existing["status"]
                    if target_status not in ALLOWED_TRANSITIONS.get(current_status, set()):
                        # Sự kiện đến sai thứ tự / trễ (ví dụ: payment.paid đến sau khi đã refunded)
                        outcome = f"out_of_order_ignored:{current_status}->{target_status}"
                        conn.execute(
                            "UPDATE processed_events SET outcome = ? WHERE event_id = ?",
                            (outcome, event_id),
                        )
                        conn.commit()
                        return (
                            jsonify(
                                status="out_of_order_ignored",
                                event_id=event_id,
                                current_status=current_status,
                                attempted_status=target_status,
                            ),
                            200,
                        )

                    new_paid_count = existing["paid_count"] + (1 if target_status == "paid" else 0)
                    new_revenue = existing["revenue_credited"]
                    if target_status == "paid":
                        new_revenue += amount
                    elif target_status == "refunded":
                        refunded_amt = int(data.get("refunded_amount", amount))
                        new_revenue = max(0, new_revenue - refunded_amt)

                    conn.execute(
                        """
                        UPDATE merchant_orders
                        SET status = ?, paid_count = ?, revenue_credited = ?, last_event_occurred_at = ?, updated_at = ?
                        WHERE order_id = ?
                        """,
                        (target_status, new_paid_count, new_revenue, occurred_at, now_iso, order_id),
                    )
                    outcome = f"transitioned:{current_status}->{target_status}"

                conn.execute(
                    "UPDATE processed_events SET outcome = ? WHERE event_id = ?",
                    (outcome, event_id),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        return (
            jsonify(
                status="processed",
                event_id=event_id,
                order_id=order_id,
                new_order_status=target_status,
                outcome=outcome,
            ),
            200,
        )

    return app


if __name__ == "__main__":
    app = create_merchant_app()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5110")), debug=False)
