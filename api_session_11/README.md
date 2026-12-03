# Buổi 11 – Hands-on: Thiết kế Webhook cho Hệ thống Thanh toán

## Đề bài

> **Tình huống**: Cổng thanh toán cần thông báo cho merchant khi giao dịch chuyển trạng thái (`paid`, `failed`, `refunded`).
>
> - **a.** Viết payload JSON của sự kiện `payment.paid` — chứa những trường nào?
> - **b.** Merchant endpoint sập ở lần gửi đầu. Server sẽ làm gì? Merchant nhận cùng sự kiện hai lần thì sao?
> - **c.** Đề xuất header xác thực và cơ chế bỏ qua sự kiện đã xử lý.
>
> *Gợi ý*: một `id` duy nhất cho mỗi sự kiện (không phải mỗi lần gửi) là chìa khóa cho câu **b** và **c**.

---

## Cấu trúc thư mục (`api_session_11`)

```text
api_session_11/
├── README.md                              ← (file này — lời giải đầy đủ a, b, c + hướng dẫn chạy)
├── requirements.txt                       ← Flask, requests, pytest
├── pytest.ini                             ← Cấu hình pytest
├── webhook_security.py                    ← Ký & xác thực HMAC-SHA256 + Timestamp chống replay
├── merchant_receiver.py                   ← Flask Merchant Webhook Receiver (idempotency + state guard)
├── gateway_sender.py                      ← Payment Gateway Dispatcher (retry + exponential backoff + jitter + DLQ)
├── demo_run.py                            ← Kịch bản chạy thử tự động 5 tình huống (Slide 33 & 34)
├── schemas/
│   ├── webhook_event.schema.json          ← JSON Schema (Draft 2020-12) cho 3 sự kiện thanh toán
│   ├── payment_paid.example.json          ← Mẫu payload sự kiện payment.paid
│   ├── payment_failed.example.json        ← Mẫu payload sự kiện payment.failed
│   └── payment_refunded.example.json      ← Mẫu payload sự kiện payment.refunded
└── tests/
    └── test_webhook.py                    ← Bộ kiểm thử tự động pytest (6 test cases)
```

---

## Câu a — Thiết kế Payload JSON cho sự kiện `payment.paid`

### 1. Payload JSON mẫu ([`schemas/payment_paid.example.json`](./schemas/payment_paid.example.json))

```json
{
  "id": "evt_01JDX9K2M8P4Q7R5S6T8V0W1XY",
  "type": "payment.paid",
  "api_version": "2026-01-01",
  "occurred_at": "2026-12-02T08:15:30Z",
  "livemode": true,
  "data": {
    "payment_id": "pay_9f8a7b6c5d4e",
    "order_id": "ord_20261202_0042",
    "merchant_id": "mch_shop_vn_01",
    "status": "paid",
    "previous_status": "pending",
    "amount": 250000,
    "currency": "VND",
    "payment_method": {
      "type": "card",
      "brand": "visa",
      "last4": "4242"
    },
    "paid_at": "2026-12-02T08:15:29Z",
    "metadata": {
      "customer_ref": "cus_1089",
      "channel": "web"
    }
  }
}
```

### 2. Giải thích từng nhóm trường & lý do thiết kế

| Trường | Kiểu | Bắt buộc | Vai trò thiết kế |
|--------|------|----------|------------------|
| `id` | `string` (`evt_...`) | Có | **Khóa duy nhất cho mỗi sự kiện nghiệp vụ**, giữ **nguyên không đổi** qua mọi lần retry (khác với `delivery_id` của từng lần gọi HTTP). Là chìa khóa để merchant deduplicate. |
| `type` | `enum` | Có | Tên sự kiện theo quy ước `<resource>.<action>`: `payment.paid`, `payment.failed`, `payment.refunded` để merchant route đúng handler. |
| `api_version` | `string` | Có | Phiên bản schema payload (`YYYY-MM-DD`) giúp cổng thanh toán nâng cấp cấu trúc mà không làm vỡ merchant cũ. |
| `occurred_at` | `ISO-8601 UTC` | Có | Thời điểm nghiệp vụ thực sự xảy ra (không phải lúc gửi HTTP), giúp phát hiện sự kiện đến trễ / sai thứ tự. |
| `livemode` | `boolean` | Có | Phân biệt giao dịch thật (`true`) với sandbox/test (`false`) để tránh cộng nhầm tiền thật từ môi trường test. |
| `data.payment_id` | `string` | Có | Định danh giao dịch ở cổng thanh toán để đối soát (reconciliation). |
| `data.order_id` | `string` | Có | Định danh đơn hàng phía merchant để ánh xạ trực tiếp tới đơn cần cập nhật. |
| `data.merchant_id` | `string` | Có | Xác định merchant đích (hữu ích với hệ thống multi-tenant / platform). |
| `data.status` & `previous_status` | `enum` | Có | Trạng thái mới (`paid`) và trạng thái trước đó (`pending`), hỗ trợ kiểm tra chuyển trạng thái hợp lệ. |
| `data.amount` & `data.currency` | `integer`, `ISO-4217` | Có | Lưu số tiền bằng **số nguyên theo đơn vị nhỏ nhất** (minor unit: VND đồng, USD cent) để **tránh sai số dấu phẩy động (`float`)**; luôn đi kèm mã tiền tệ (`VND`, `USD`). |
| `data.payment_method` | `object` | Tùy chọn | Chỉ chứa thông tin đã che giấu an toàn (`brand`, `last4`), **tuyệt đối không gửi số thẻ đầy đủ/CVV (PCI-DSS)**. |
| `data.paid_at` | `ISO-8601 UTC` | Có | Dấu thời gian thanh toán thành công dùng cho hóa đơn và đối soát kế toán. |
| `data.metadata` | `object` | Tùy chọn | Dữ liệu tương quan (correlation) mà merchant đính kèm lúc tạo giao dịch (`customer_ref`, `channel`). |

*(Tham khảo thêm mẫu payload `payment.failed`, `payment.refunded` và JSON Schema đầy đủ trong thư mục [`schemas/`](./schemas/).)*

---

## Câu b — Xử lý khi Merchant Endpoint sập & khi nhận cùng sự kiện hai lần

### 1. Luồng tổng thể (At-Least-Once Delivery + Idempotent Receiver)

```mermaid
sequenceDiagram
    participant GW as Payment Gateway (Sender)
    participant M as Merchant Endpoint (Receiver)
    participant DB as Merchant DB

    Note over GW: Giao dịch chuyển sang paid<br/>Sinh event_id = evt_01... (CỐ ĐỊNH)

    GW->>M: Attempt #1 (delivery_id=dlv_1, event_id=evt_01...)
    M-->>GW: 500 Internal Server Error (hoặc timeout)
    Note over GW: Lỗi tạm thời -> chờ Exponential Backoff + Jitter

    GW->>M: Attempt #2 (delivery_id=dlv_2, CÙNG event_id=evt_01...)
    M->>DB: BEGIN TX -> INSERT processed_events(evt_01...) + UPDATE order=paid
    DB-->>M: COMMIT OK
    M-->>GW: 200 OK {"status": "processed"}

    Note over GW,M: Giả sử mạng rớt mất gói 200 OK nên Gateway gửi lại lần 3:
    GW->>M: Attempt #3 (delivery_id=dlv_3, CÙNG event_id=evt_01...)
    M->>DB: INSERT processed_events(evt_01...) -> UNIQUE conflict!
    Note over M: Bỏ qua nghiệp vụ (KHÔNG cộng tiền/giao hàng lần 2)
    M-->>GW: 200 OK {"status": "duplicate_ignored"}
```

### 2. Merchant endpoint sập ở lần gửi đầu — Server (Cổng thanh toán) sẽ làm gì?

Cổng thanh toán thực hiện gửi webhook theo mô hình **bất đồng bộ qua hàng đợi (queue)** với chính sách **retry có giới hạn**:

1. **Giữ nguyên `event_id`, sinh `delivery_id` mới**: Mọi lần gửi lại đều mang **cùng `id: "evt_..."`** của sự kiện ban đầu, nhưng có `X-Webhook-Delivery-Id` và `X-Webhook-Attempt` tăng dần để dễ truy vết log.
2. **Phân loại lỗi nên retry vs không retry**:
   - **Có retry**: lỗi kết nối mạng, timeout (thường đặt timeout ngắn `5–10s`), HTTP `408`, `429`, `500`, `502`, `503`, `504`.
   - **Không retry mù quáng**: HTTP `400`, `401`, `403`, `404` (lỗi hợp đồng API, sai secret, sai URL) — dừng sớm và gửi cảnh báo cho merchant sửa cấu hình.
3. **Exponential Backoff + Jitter**:
   - Tăng dần thời gian chờ giữa các lần thử (ví dụ: `1s → 2s → 4s → 8s → 16s → ...` hoặc production `5s → 30s → 2m → 10m → 1h → 6h`).
   - Cộng thêm **jitter** (ngẫu nhiên hóa khoảng chờ) để tránh hiệu ứng **thundering herd** khi merchant vừa khởi động lại.
   - Tôn trọng header `Retry-After` nếu merchant trả `429` hoặc `503`.
4. **Giới hạn số lần thử & Dead Letter Queue (DLQ)**:
   - Sau khi vượt quá `max_attempts` hoặc tổng thời gian tối đa (ví dụ 24–72 giờ), server **dừng retry**, chuyển sự kiện sang **Dead Letter Queue (DLQ)**, cảnh báo merchant (email/dashboard), và cung cấp nút/API **replay** hoặc endpoint `GET /payments/{id}` để merchant tự đối soát lại.

### 3. Merchant nhận cùng sự kiện hai lần thì sao?

Vì webhook có retry chỉ đảm bảo **at-least-once delivery** (giao *ít nhất một lần*, không mặc định *đúng một lần* — ví dụ merchant đã xử lý xong nhưng response `200` bị rớt mạng khiến gateway gửi lại), nên merchant **bắt buộc phải thiết kế idempotent**:

- **Nếu KHÔNG chống trùng**: Merchant sẽ cộng doanh thu 2 lần, tạo 2 vận đơn giao hàng, gửi 2 email xác nhận hoặc cấp 2 gói dịch vụ cho 1 lần thanh toán.
- **Khi CÓ chống trùng bằng `event_id`**:
  - Lần đầu nhận `evt_01...`: ghi nhận `event_id`, cập nhật đơn hàng sang `paid`, cộng doanh thu 1 lần và trả `200 OK`.
  - Lần hai nhận lại `evt_01...`: phát hiện `event_id` đã tồn tại → **bỏ qua hoàn toàn logic nghiệp vụ** (không cộng tiền/giao hàng lại) và **vẫn trả `200 OK`** (`{"status": "duplicate_ignored"}`) để cổng thanh toán biết đã xử lý xong và dừng retry.
- **Xử lý thêm trường hợp đến sai thứ tự (Out-of-Order)**:
  - Webhook có thể đến trễ/đảo thứ tự (ví dụ `payment.paid` gửi lại đến sau khi `payment.refunded` đã xử lý).
  - Merchant kiểm tra **máy trạng thái hợp lệ** (`pending → paid → refunded`, `pending → failed`) kết hợp `occurred_at` để không ghi đè ngược trạng thái mới bằng sự kiện cũ hơn.

---

## Câu c — Đề xuất Header xác thực & Cơ chế bỏ qua sự kiện đã xử lý

### 1. Bộ HTTP Header xác thực đề xuất ([`webhook_security.py`](./webhook_security.py))

```http
POST /webhooks/payments HTTP/1.1
Host: merchant.example.com
Content-Type: application/json
X-Webhook-Id: evt_01JDX9K2M8P4Q7R5S6T8V0W1XY
X-Webhook-Delivery-Id: dlv_84a2c91f0b3e
X-Webhook-Timestamp: 1796199330
X-Webhook-Signature: v1=7c9e6679742540de944b6d8a...
X-Webhook-Attempt: 1
```

- **Thuật toán ký**:
  $$\text{signature} = \text{HMAC-SHA256}\bigl(\text{webhook\_secret},\ \text{"}\langle\text{timestamp}\rangle.\langle\text{raw\_body}\rangle\text{"}\bigr)$$
- **Quy trình xác thực phía Merchant**:
  1. **Chỉ nhận qua HTTPS (TLS)** để chống nghe lén và sửa gói tin trên đường truyền.
  2. **Kiểm tra `X-Webhook-Timestamp`**: từ chối (`401`) nếu `|now - timestamp| > 300s` (5 phút) để chống **Replay Attack** (kẻ tấn công bắt lại gói tin cũ hợp lệ rồi phát lại sau).
  3. **Tính lại HMAC trên RAW request body bytes** (trước khi parse JSON — vì parse rồi `json.dumps` lại có thể đổi khoảng trắng/thứ tự key làm lệch chữ ký).
  4. **So sánh hằng thời gian (`hmac.compare_digest`)** để chống **Timing Attack**.
  5. **Hỗ trợ phiên bản khóa (`v1=`) & xoay khóa không downtime**: cho phép gửi nhiều chữ ký phân tách bởi dấu phẩy (`v1=sig_old,v1=sig_new`) trong giai đoạn key rotation; khớp một chữ ký hợp lệ là chấp nhận.
  6. **Kiểm tra nhất quán**: xác nhận `X-Webhook-Id == payload.id` (nếu lệch trả `400`).

### 2. Cơ chế bỏ qua sự kiện đã xử lý (Idempotent Deduplication)

Để an toàn ngay cả khi 2 request trùng lặp đến **đồng thời (race condition)**, không dùng kiểu kiểm tra rời rạc `if not exists -> process -> insert` trong RAM, mà dùng **ràng buộc `PRIMARY KEY / UNIQUE` ở Database trong cùng một transaction** ([`merchant_receiver.py`](./merchant_receiver.py)):

```sql
CREATE TABLE processed_events (
    event_id     TEXT PRIMARY KEY,          -- Ràng buộc duy nhất ở tầng DB
    event_type   TEXT NOT NULL,
    payment_id   TEXT NOT NULL,
    order_id     TEXT NOT NULL,
    delivery_id  TEXT,
    occurred_at  TEXT NOT NULL,
    outcome      TEXT NOT NULL,
    received_at  TEXT NOT NULL
);
```

**Luồng xử lý nguyên tử (Atomic Transaction):**
1. Mở transaction (`BEGIN IMMEDIATE` trên SQLite hoặc `BEGIN` trên PostgreSQL).
2. Thực hiện `INSERT INTO processed_events (event_id, ...) VALUES (...)`.
   - Nếu **trùng khóa (`IntegrityError` / `ON CONFLICT DO NOTHING` trả 0 dòng)** → `ROLLBACK`, bỏ qua nghiệp vụ và trả **`200 OK`** (`duplicate_ignored`).
3. Nếu insert thành công → kiểm tra máy trạng thái đơn hàng (`ALLOWED_TRANSITIONS`) và cập nhật bảng `merchant_orders` (trạng thái + doanh thu) trong **cùng transaction đó**.
4. `COMMIT` transaction → trả **`200 OK`** (`processed`).
   - Nếu có lỗi DB/crash ở giữa bước 3 → `ROLLBACK` cả `processed_events`, trả **`500`** để cổng thanh toán retry lại sạch sẽ (không bị kẹt trạng thái "đã lưu event_id nhưng chưa cập nhật đơn hàng").
5. **Lưu trữ & TTL**: giữ bản ghi `processed_events` tối thiểu bằng hoặc dài hơn cửa sổ retry tối đa của cổng thanh toán (ví dụ 7–30 ngày) trước khi archive/dọn định kỳ.
6. **Xử lý tác vụ nặng bất đồng bộ**: với hệ thống tải cao, merchant có thể verify chữ ký + lưu `event_id` vào DB/queue nội bộ rồi trả `200 OK` nhanh (< 2–3 giây), để worker nền xử lý gửi email/xuất hóa đơn nhằm tránh timeout gây retry không cần thiết.

---

## Hướng dẫn chạy Demo & Kiểm thử tự động

### 1. Cài đặt thư viện
```bash
cd api_session_11
pip install -r requirements.txt
```

### 2. Chạy kịch bản Demo tự động 
```bash
python demo_run.py
```
Demo sẽ lần lượt chạy và in ra kết quả 5 kịch bản:
1. Lần gửi đầu receiver trả **`500`** → sender chờ **exponential backoff + jitter** → retry lần 2 thành công **`200`**.
2. Gửi trùng cùng `event_id` lần nữa → receiver trả **`200 duplicate_ignored`**, `paid_count` vẫn bằng `1` (không cộng tiền 2 lần).
3. Request sai chữ ký HMAC → trả **`401 Unauthorized`** và sender dừng ngay (không retry mù quáng).
4. Replay attack với `X-Webhook-Timestamp` cũ 600 giây → trả **`401 Unauthorized`**.
5. Đơn hàng chuyển `paid → refunded`, sau đó nhận sự kiện `payment.paid` đến trễ → receiver ghi nhận **`out_of_order_ignored`**, không ghi đè ngược trạng thái.

### 3. Chạy bộ kiểm thử tự động `pytest`
```bash
pytest -v
```

### 4. Chạy Merchant Server riêng để test bằng Postman / `curl`
```bash
# Terminal 1: chạy merchant receiver (giả lập lần đầu trả 500)
SIMULATE_FIRST_N_500=1 python merchant_receiver.py   # http://127.0.0.1:5110

# Xem danh sách đơn hàng và sự kiện đã xử lý:
curl -s http://127.0.0.1:5110/merchant/orders
curl -s http://127.0.0.1:5110/merchant/events
```
