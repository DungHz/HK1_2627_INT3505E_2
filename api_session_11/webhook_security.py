"""Module ký và xác thực chữ ký Webhook bằng HMAC-SHA256 + Timestamp chống Replay Attack.

Quy ước header (Câu c):
  - X-Webhook-Id:          ID duy nhất của sự kiện (evt_...), giữ nguyên qua mọi lần retry
  - X-Webhook-Delivery-Id: ID duy nhất cho từng lần gửi thử (dlv_...), dùng để trace log
  - X-Webhook-Timestamp:   Unix timestamp (giây UTC) lúc cổng thanh toán ký request
  - X-Webhook-Signature:   "v1=<hex_hmac_sha256(secret, f'{timestamp}.{raw_body}')>"
  - X-Webhook-Attempt:     Số thứ tự lần gửi thử (1, 2, 3, ...)
"""

from __future__ import annotations

import hashlib
import hmac
import time


DEFAULT_TOLERANCE_SECONDS = 300  # Cửa sổ 5 phút chống replay attack


def compute_signature(secret: str, timestamp: str, raw_body: bytes) -> str:
    """Tính chữ ký HMAC-SHA256 trên chuỗi `<timestamp>.<raw_body>` (raw bytes)."""
    signed_payload = timestamp.encode("utf-8") + b"." + raw_body
    digest = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    return f"v1={digest}"


def build_webhook_headers(
    *,
    secret: str,
    event_id: str,
    delivery_id: str,
    raw_body: bytes,
    attempt: int = 1,
    timestamp: int | None = None,
) -> dict[str, str]:
    """Tạo đầy đủ bộ HTTP headers chuẩn để cổng thanh toán gửi sang merchant."""
    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    signature = compute_signature(secret=secret, timestamp=ts, raw_body=raw_body)
    return {
        "Content-Type": "application/json",
        "X-Webhook-Id": event_id,
        "X-Webhook-Delivery-Id": delivery_id,
        "X-Webhook-Timestamp": ts,
        "X-Webhook-Signature": signature,
        "X-Webhook-Attempt": str(attempt),
    }


def verify_webhook_signature(
    *,
    secret: str,
    timestamp_header: str | None,
    signature_header: str | None,
    raw_body: bytes,
    now: int | None = None,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> tuple[bool, str]:
    """Xác thực tính toàn vẹn, nguồn gốc và độ mới của webhook request.

    Hỗ trợ nhiều chữ ký phân tách bởi dấu phẩy (ví dụ khi xoay khóa secret: `v1=old,v1=new`).
    Sử dụng `hmac.compare_digest` để chống timing attack.
    """
    if not timestamp_header or not signature_header:
        return False, "missing X-Webhook-Timestamp or X-Webhook-Signature header"

    try:
        ts_int = int(timestamp_header)
    except ValueError:
        return False, "invalid X-Webhook-Timestamp format"

    current_ts = int(time.time()) if now is None else int(now)
    if abs(current_ts - ts_int) > tolerance_seconds:
        return False, f"timestamp outside tolerance window ({tolerance_seconds}s) — possible replay attack"

    expected = compute_signature(secret=secret, timestamp=timestamp_header, raw_body=raw_body)
    candidates = [part.strip() for part in signature_header.split(",") if part.strip()]
    for candidate in candidates:
        if hmac.compare_digest(candidate, expected):
            return True, "ok"

    return False, "invalid webhook signature"
