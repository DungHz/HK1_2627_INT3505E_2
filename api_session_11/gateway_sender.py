"""Payment Gateway Webhook Sender — Retry có giới hạn với Exponential Backoff + Jitter & DLQ.

Quy tắc thiết kế (Câu b & Slide 29, 31):
  - Mỗi sự kiện nghiệp vụ sinh 1 `event_id` DUY NHẤT (giữ nguyên qua tất cả các lần retry).
  - Mỗi lần thử gửi sinh 1 `delivery_id` riêng (`dlv_...`) để trace log & debug.
  - Chỉ retry khi lỗi mạng/timeout hoặc HTTP 408 / 429 / 5xx.
  - KHÔNG retry mù quáng khi gặp 400 / 401 / 403 / 404 (lỗi hợp đồng / chữ ký cần xử lý trước).
  - Tăng thời gian chờ theo Exponential Backoff + Jitter, tôn trọng header `Retry-After` nếu có.
  - Sau khi hết `max_attempts` -> đẩy sự kiện vào Dead Letter Queue (DLQ) để cảnh báo & replay sau.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import random
import time
from typing import Any, Callable
import uuid

import requests

from webhook_security import build_webhook_headers

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


@dataclass
class DeliveryAttemptLog:
    attempt: int
    delivery_id: str
    status_code: int | None
    error: str | None
    response_body: str | None
    backoff_seconds: float


@dataclass
class DeliveryResult:
    event_id: str
    delivered: bool
    dead_lettered: bool
    attempts: list[DeliveryAttemptLog] = field(default_factory=list)


def create_payment_event(
    *,
    event_type: str,
    payment_id: str,
    order_id: str,
    amount: int,
    currency: str = "VND",
    merchant_id: str = "mch_shop_vn_01",
    previous_status: str = "pending",
    extra_data: dict[str, Any] | None = None,
    event_id: str | None = None,
    occurred_at: str | None = None,
) -> dict[str, Any]:
    """Tạo payload JSON chuẩn cho payment.paid / payment.failed / payment.refunded."""
    status = event_type.split(".", 1)[1]
    now_iso = occurred_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data: dict[str, Any] = {
        "payment_id": payment_id,
        "order_id": order_id,
        "merchant_id": merchant_id,
        "status": status,
        "previous_status": previous_status,
        "amount": amount,
        "currency": currency,
    }
    if status == "paid":
        data["paid_at"] = now_iso
        data["payment_method"] = {"type": "card", "brand": "visa", "last4": "4242"}
    elif status == "failed":
        data["failed_at"] = now_iso
        data["failure_code"] = "insufficient_funds"
        data["failure_message"] = "Card has insufficient funds."
    elif status == "refunded":
        data["refund_id"] = f"ref_{uuid.uuid4().hex[:12]}"
        data["refunded_amount"] = amount
        data["refunded_at"] = now_iso
        data["reason"] = "customer_requested"

    if extra_data:
        data.update(extra_data)

    return {
        "id": event_id or f"evt_{uuid.uuid4().hex[:20]}",
        "type": event_type,
        "api_version": "2026-01-01",
        "occurred_at": now_iso,
        "livemode": True,
        "data": data,
    }


def compute_backoff_seconds(
    attempt: int,
    *,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    retry_after_header: str | None = None,
    jitter_fn: Callable[[float, float], float] = random.uniform,
) -> float:
    """Tính khoảng chờ Exponential Backoff + Jitter, ưu tiên tôn trọng Retry-After."""
    if retry_after_header:
        try:
            retry_after = float(retry_after_header)
            if retry_after > 0:
                return min(retry_after, max_delay)
        except ValueError:
            pass
    exp_delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
    # Full/Equal jitter: tránh thundering herd khi nhiều merchant cùng hồi phục
    half = exp_delay / 2.0
    return round(half + jitter_fn(0.0, half), 3)


class WebhookDispatcher:
    """Bộ phát webhook phía cổng thanh toán có retry, backoff + jitter và Dead Letter Queue."""

    def __init__(
        self,
        *,
        secret: str,
        max_attempts: int = 4,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
        timeout_seconds: float = 5.0,
        http_post: Callable[..., Any] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.secret = secret
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.timeout_seconds = timeout_seconds
        self._http_post = http_post or requests.post
        self._sleep = sleep_fn
        self.dead_letter_queue: list[dict[str, Any]] = []

    def send_event(self, target_url: str, event: dict[str, Any]) -> DeliveryResult:
        """Gửi cùng 1 sự kiện (giữ nguyên event['id']) với chính sách retry có giới hạn."""
        raw_body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        event_id = event["id"]
        result = DeliveryResult(event_id=event_id, delivered=False, dead_lettered=False)

        for attempt in range(1, self.max_attempts + 1):
            delivery_id = f"dlv_{uuid.uuid4().hex[:12]}"
            headers = build_webhook_headers(
                secret=self.secret,
                event_id=event_id,
                delivery_id=delivery_id,
                raw_body=raw_body,
                attempt=attempt,
            )

            status_code: int | None = None
            resp_body: str | None = None
            retry_after: str | None = None
            err_msg: str | None = None

            try:
                resp = self._http_post(
                    target_url,
                    data=raw_body,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                status_code = resp.status_code
                resp_body = resp.get_data(as_text=True) if hasattr(resp, "get_data") else getattr(resp, "text", "")
                retry_after = resp.headers.get("Retry-After")
            except Exception as exc:
                err_msg = str(exc)

            # 2xx -> Giao thành công, dừng retry
            if status_code is not None and 200 <= status_code < 300:
                result.attempts.append(
                    DeliveryAttemptLog(attempt, delivery_id, status_code, None, resp_body, 0.0)
                )
                result.delivered = True
                return result

            # 4xx không thuộc nhóm retryable (400/401/403/404) -> KHÔNG retry mù quáng
            should_retry = (status_code is None) or (status_code in RETRYABLE_STATUS_CODES)
            if not should_retry or attempt == self.max_attempts:
                result.attempts.append(
                    DeliveryAttemptLog(attempt, delivery_id, status_code, err_msg, resp_body, 0.0)
                )
                result.dead_lettered = True
                self.dead_letter_queue.append(
                    {
                        "event_id": event_id,
                        "target_url": target_url,
                        "event": event,
                        "last_status": status_code,
                        "last_error": err_msg,
                        "attempts": attempt,
                        "dead_lettered_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                return result

            delay = compute_backoff_seconds(
                attempt,
                base_delay=self.base_delay,
                max_delay=self.max_delay,
                retry_after_header=retry_after,
            )
            result.attempts.append(
                DeliveryAttemptLog(attempt, delivery_id, status_code, err_msg, resp_body, delay)
            )
            self._sleep(delay)

        return result
