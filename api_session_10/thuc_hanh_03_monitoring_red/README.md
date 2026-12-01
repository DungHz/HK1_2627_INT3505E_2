# Phần 3 · Thực hành 6.2 — Lộ RED Metrics từ Flask bằng `prometheus_flask_exporter`

## Mục tiêu
Triển khai vòng đời 1 metric đầy đủ theo Slide 18: **Instrument (Flask)** → **Scrape (Prometheus)** → **Visualize (Grafana RED dashboard)** → **Alert (`rules/alert.yml`)**.

## Cấu trúc thư mục
- [`app.py`](./app.py): Flask API với `POST /orders`, `GET /health` (không track qua `@metrics.do_not_track()`) và `/metrics` xuất histogram `flask_http_request_duration_seconds_*` + counter `flask_http_request_total` với bucket độ trễ tối ưu.
- [`gunicorn.conf.py`](./gunicorn.conf.py): Ví dụ cấu hình `PROMETHEUS_MULTIPROC_DIR` và `child_exit` hook khi chạy Gunicorn multi-worker.
- [`prometheus.yml`](./prometheus.yml): Cấu hình scrape `flask-api` (`app:8000/metrics`, `env: prod`), `redis-exp:9121`, và nạp `rules/alert.yml`.
- [`rules/alert.yml`](./rules/alert.yml): Rule cảnh báo `ApiP95High` (`p95 > 1s` trong 5 phút) và `ApiErrorRateHigh` (`5xx > 5%`).
- [`grafana/`](./grafana/): Datasource Prometheus và dashboard `flask-api · RED` (Rate, Error %, Duration p95) được provision tự động.
- [`docker-compose.yml`](./docker-compose.yml): Chạy trọn bộ Flask + Redis + Redis Exporter + Prometheus + Grafana.

## Kiểm thử nhanh
```bash
# Kiểm thử unit test (/metrics xuất đủ histogram & counter)
pytest -v

# Chạy toàn bộ stack với Docker Compose
docker compose up -d --build
# Prometheus: http://localhost:9090 (Targets & Alerts)
# Grafana:    http://localhost:3000 (admin / admin)
```
