# Thực hành tổng hợp — Đưa Flask API `/api/orders` lên Production-Ready

## Tình huống (Slide 22)
Đưa Flask API `/api/orders` (`POST`, `GET/:id`, `PATCH/:id`) đang chạy trên localhost lên server Ubuntu 22.04 public phục vụ ~2.000 user/ngày trong 2 tuần, hoàn thiện đủ 3 mảng **Change**, **Security**, **Monitoring**.

---

## Đối chiếu checklist 21 hạng mục (Slide 22)

### 📦 Phần 1 — Change (Deploy an toàn)
- [x] **Dockerfile multi-stage, non-root**: [`Dockerfile`](./Dockerfile) (`python:3.12-slim` builder `/opt/venv`, runtime `USER 65532:65532`).
- [x] **Compose: flask, postgres, redis; backup DB**: [`docker-compose.yml`](./docker-compose.yml) + [`scripts/backup_db.sh`](./scripts/backup_db.sh) (`pg_dump` nén gzip + retention 14 ngày).
- [x] **GitHub Actions: test → build → promote/deploy**: [`.github/workflows/ci-cd.yml`](./.github/workflows/ci-cd.yml) có lint (`flake8`), static security scan (`bandit`), `pytest`, deploy `staging` + manual gate `production`.
- [x] **Image immutable theo git SHA/digest**: build tag `${{ github.sha }}` và xuất `RepoDigests`.
- [x] **`/livez` riêng `/readyz` và smoke-test**: [`app.py`](./app.py) tách `/livez` (process) và `/readyz` (`SELECT 1` DB) + [`scripts/smoke_test.sh`](./scripts/smoke_test.sh).
- [x] **Gunicorn worker do load test quyết định**: [`gunicorn.conf.py`](./gunicorn.conf.py) (`gthread`, 2 workers × 4 threads mặc định, tune qua env sau load test).
- [x] **TLS + reverse proxy, giới hạn body size**: [`nginx/nginx.conf`](./nginx/nginx.conf) (TLS 1.2/1.3, 301 HTTP→HTTPS, `client_max_body_size 1m`, `server_tokens off`).

### 🔒 Phần 2 — Security (Chặn lỗ hổng phổ biến)
- [x] **Secrets qua env/secret store, không commit `.env`**: [`.env.example`](./.env.example), fail-fast nếu thiếu `JWT_SECRET`/`DATABASE_URL`.
- [x] **Login limit theo IP; `POST /api/orders` theo user**: `POST /api/auth/login` giới hạn `5/minute;20/hour` theo IP; `POST /api/orders` giới hạn `20/minute` theo JWT `sub`.
- [x] **JWT verify `exp`/`sub`/chữ ký trên protected route**: `HS256` bắt buộc `sub`, `exp`, `role`.
- [x] **SQLAlchemy/parameterized SQL; object authz**: ORM + kiểm tra BOLA (`order.owner_id == g.user["sub"]`) và BFLA (chỉ `admin` được confirm đơn).
- [x] **Validate JSON theo schema + giới hạn dữ liệu**: Marshmallow `unknown = RAISE` chặn mass assignment, kiểm tra phạm vi `quantity`, `unit_price_cents`, độ dài chuỗi.
- [x] **HTTPS/HSTS; CSP**: `Flask-Talisman` (`force_https`, HSTS 1 năm `includeSubDomains`, `CSP: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`).
- [x] **Security scan staging + test phân quyền**: `bandit` trong CI + bộ test auth/authz/negative JWT trong [`tests/test_orders_api.py`](./tests/test_orders_api.py).

### 📊 Phần 3 — Monitoring (Nhìn thấy vấn đề)
- [x] **`/metrics` chỉ cho scrape nội bộ**: Nginx chặn public (`deny all; return 403`) + Flask kiểm tra IP nội bộ / `X-Metrics-Token`.
- [x] **RED metrics**: `prometheus_flask_exporter` với custom SLO latency buckets.
- [x] **JSON log với `request_id`/`trace_id`, tránh PII**: `python-json-logger` đọc `X-Request-ID` & W3C `traceparent`, không ghi token hay mật khẩu.
- [x] **Dashboard RED + USE cho host/DB**: [`monitoring/grafana/dashboards/orders-red-use.json`](./monitoring/grafana/dashboards/orders-red-use.json) + `node-exporter`, `postgres-exporter`, `redis-exporter`.
- [x] **Alert theo SLO, đủ mẫu trong 5 phút**: [`monitoring/rules/slo_alerts.yml`](./monitoring/rules/slo_alerts.yml) yêu cầu `increase(...[5m]) > 30` trước khi kích hoạt cảnh báo.
- [x] **Định nghĩa SLI / SLO & Error Budget**: xem mục dưới đây.
- [x] **Postmortem & quy trình rollback/kill switch**: [`docs/RUNBOOK_ROLLBACK_POSTMORTEM.md`](./docs/RUNBOOK_ROLLBACK_POSTMORTEM.md) + biến `ORDERS_KILL_SWITCH=true` ngưng nhận đơn ngay lập tức (`503`).

---

## Định nghĩa SLI / SLO & Error Budget (Cửa sổ 30 ngày)

| Loại | SLI (Chỉ số đo được) | SLO (Mục tiêu nội bộ) | Error Budget (30 ngày) |
|------|----------------------|-----------------------|------------------------|
| **Availability** | Tỉ lệ HTTP request `/api/orders*` không trả `5xx`: `1 - (5xx / total)` | **99.9%** trong 30 ngày | **0.1%** (~**43.2 phút** downtime tương đương / 30 ngày, hoặc tối đa ~30 request lỗi trên 30.000 request/ngày × 30 ngày = 900 request lỗi/tháng) |
| **Latency** | Tỉ lệ request `/api/orders*` hoàn tất trong `< 300ms` (đo bằng histogram bucket `le="0.3"`) | **99.0%** request `< 300ms` trong 30 ngày | **1.0%** request được phép chậm hơn 300ms |

### Chính sách Error Budget
- **Còn > 50% budget**: tiếp tục release tính năng mới bình thường qua CI/CD.
- **Còn 10% – 50% budget**: rà soát slow query / lỗi 5xx gần nhất, tăng cường kiểm thử staging trước khi promote.
- **Cạn budget (0%)**: **đóng băng release tính năng mới**, toàn bộ đội ngũ ưu tiên xử lý độ ổn định (stability sprint), tối ưu DB/cache và viết postmortem cho các sự cố gây đốt budget.

## Kiểm thử nhanh
```bash
pytest -v
bandit -q -r app.py gunicorn.conf.py
```
