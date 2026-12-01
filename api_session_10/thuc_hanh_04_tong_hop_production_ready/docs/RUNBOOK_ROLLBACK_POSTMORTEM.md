# Runbook: Rollout, Rollback, Kill Switch, Load Test & Postmortem

## 1. Ước tính tải & Gunicorn Worker Sizing (2.000 user/ngày)
- **Lưu lượng trung bình**: 2.000 user/ngày × ~15 request/user ≈ 30.000 request/ngày (~0.35 req/s trung bình).
- **Giờ cao điểm (peak burst ×10–20)**: ~10–25 req/s, độ trễ mục tiêu p95 < 300ms (SLO).
- **Cấu hình khởi điểm cho VM Ubuntu 22.04 (2 vCPU, 4GB RAM)**:
  - `GUNICORN_WORKERS=2`, `GUNICORN_THREADS=4`, `worker_class=gthread` → phục vụ đồng thời 8 request I/O-bound (DB/Redis).
  - Sau khi chạy load test (Locust/k6 ở 50 req/s trong 10 phút), điều chỉnh số worker dựa trên CPU Utilization (<70%), p95 latency (<300ms), và PostgreSQL connection pool (không vượt quá `max_connections`).

## 2. Quy trình Rollout an toàn
1. Mở Pull Request → GitHub Actions chạy `flake8`, `bandit`, `pytest` (chặn merge nếu fail).
2. Merge vào `main` → build Docker image immutable, gắn tag `${{ github.sha }}` và xuất **digest**.
3. Tự động deploy lên `staging` → chạy `scripts/smoke_test.sh` + kiểm thử phân quyền BOLA thủ công.
4. Reviewer phê duyệt manual gate (`environment: production`).
5. Trước khi nâng cấp production: chạy `scripts/backup_db.sh` để chụp PostgreSQL snapshot.
6. Chạy `scripts/deploy.sh <digest> <sha>` → xác minh `/readyz` + `scripts/smoke_test.sh`.
7. Theo dõi RED + USE dashboard ít nhất 15 phút sau release.

## 3. Quy trình Rollback khẩn cấp (MTTD < 5 phút, MTTR < 5 phút)
Kích hoạt ngay khi:
- Alert `OrdersApiErrorRateBurnHigh` (5xx > 1%) hoặc `OrdersApiLatencySLOBreach` (p95 > 300ms) firing.
- Phát hiện sai lệch dữ liệu đơn hàng hoặc lỗ hổng authz sau deploy.

**Các bước thực hiện:**
1. Lấy image digest của bản ổn định trước đó từ `/opt/orders-api/current_release` hoặc GHCR history.
2. Chạy:
   ```bash
   /opt/orders-api/scripts/deploy.sh "<PREVIOUS_IMMUTABLE_DIGEST>" "<PREVIOUS_SHA>"
   /opt/orders-api/scripts/smoke_test.sh "https://orders.example.com"
   ```
3. Xác nhận 5xx giảm về < 0.1% trên Grafana RED dashboard.

## 4. Kill Switch khẩn cấp (bài học Knight Capital 2012)
Khi gặp lỗi logic nghiêm trọng cần **ngưng tạo/sửa đơn ngay lập tức** (nhưng vẫn giữ `GET` để tra cứu và `/livez` cho monitoring):
```bash
export ORDERS_KILL_SWITCH=true
docker compose up -d --no-deps api
```
- Mọi request `POST /api/orders` và `PATCH /api/orders/:id` sẽ lập tức trả `503 {"error": "orders temporarily paused by kill switch"}`.
- Sau khi khắc phục & xác minh trên staging, đặt lại `ORDERS_KILL_SWITCH=false`.

## 5. Mẫu Blameless Postmortem
```markdown
# Postmortem: [INC-YYYY-MM-DD] <Tiêu đề sự cố>
- **Mức độ nghiêm trọng**: SEV-1 / SEV-2
- **Thời gian ảnh hưởng**: HH:MM UTC – HH:MM UTC (tổng X phút)
- **Tác động Error Budget**: tiêu thụ X / 43.2 phút budget tháng (Y%)
- **Nguyên nhân gốc rễ (Root Cause)**: ...
- **Timeline**:
  - T0: Alert firing (OrdersApiErrorRateBurnHigh)
  - T+3m: On-call bật kill switch / kiểm tra JSON log theo trace_id
  - T+6m: Rollback về SHA ổn định trước đó
  - T+8m: Xác nhận metrics phục hồi
- **Điều làm tốt**: ...
- **Điều cần cải thiện (Action Items có owner & deadline)**:
  1. [ ] Thêm regression test chặn lỗi tái diễn (Owner: ..., Due: ...)
  2. [ ] Bổ sung smoke-test / alert còn thiếu (Owner: ..., Due: ...)
```
