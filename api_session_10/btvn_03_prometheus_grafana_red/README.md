# BTVN Bài 3 — Prometheus + Grafana Dashboard 4 Panel RED + Alert Rule + Xuất PNG

## Yêu cầu (Slide 23)
> Triển khai `prometheus_flask_exporter`, scrape bằng Prometheus thật, tạo dashboard Grafana với 4 panel RED + 1 alert rule. Xuất PNG dashboard.

## Cấu trúc thư mục
- [`app.py`](./app.py): Flask API gắn `prometheus_flask_exporter` với custom latency buckets, xuất `/metrics` cùng các endpoint `/api/products`, `/api/orders`, `/api/slow`, `/api/error`, `/health`.
- [`prometheus/prometheus.yml`](./prometheus/prometheus.yml): Cấu hình Prometheus thật scrape `flask-api:8000/metrics` mỗi `5s` và nạp alert rules.
- [`prometheus/rules/red_alerts.yml`](./prometheus/rules/red_alerts.yml): Rule cảnh báo Prometheus `ApiP95LatencyHigh` (`p95 > 0.5s` trong 1 phút) & `Api5xxErrorRateHigh` (`5xx > 5%`).
- [`grafana/dashboards/red-4-panels.json`](./grafana/dashboards/red-4-panels.json): Dashboard Grafana tự động provision với **4 panel RED**:
  1. **Rate** — Total & per-endpoint Request Rate (`req/s`)
  2. **Errors** — 5xx Error Rate (`%`) với ngưỡng màu xanh/cam/đỏ
  3. **Duration** — Request Latency `p50 / p95 / p99` (`s`) với ngưỡng cảnh báo `0.5s`
  4. **Breakdown** — Phân bố số lượng HTTP response theo Status Code (`200 / 201 / 400 / 500`)
- [`grafana/provisioning/alerting/alert_rules.yml`](./grafana/provisioning/alerting/alert_rules.yml): **1 Grafana Unified Alert Rule** (`Flask API p95 Latency > 500ms`) tự động nạp vào Grafana Alerting.
- [`docker-compose.yml`](./docker-compose.yml): Chạy trọn bộ **Flask API + Prometheus + Grafana + Grafana Image Renderer**.
- [`load_generator.py`](./load_generator.py): Sinh traffic hỗn hợp (2xx, 4xx, 5xx, slow) để dashboard có dữ liệu thật và kích hoạt alert rule.
- [`export_dashboard_png.ps1`](./export_dashboard_png.ps1) / [`export_dashboard_png.sh`](./export_dashboard_png.sh): Xuất trực tiếp file ảnh `dashboard_red.png` từ Grafana qua `grafana-image-renderer`.

## Hướng dẫn chạy & xuất ảnh PNG dashboard
```bash
# 1. Khởi chạy toàn bộ stack (Flask + Prometheus + Grafana + Image Renderer)
docker compose up -d --build

# 2. Kiểm tra Prometheus đang scrape target UP:
#    Mở http://localhost:9090/targets  (job "flask-red-api" -> UP)
#    Mở http://localhost:9090/alerts   (xem trạng thái ApiP95LatencyHigh)

# 3. Sinh traffic thật trong 90 giây để 4 panel RED lên biểu đồ và kích hoạt alert
python load_generator.py --url http://127.0.0.1:8000 --duration 90

# 4. Mở Grafana xem 4 panel RED + Alerting:
#    http://localhost:3000  (admin / admin)
#    Dashboard: "BTVN 03 - RED" -> "Flask API — RED Monitoring Dashboard (4 Panels)"
#    Alerting:  Alerting -> Alert rules -> "Flask API p95 Latency > 500ms"

# 5. Xuất PNG dashboard tự động (Windows PowerShell)
powershell -ExecutionPolicy Bypass -File .\export_dashboard_png.ps1
# Hoặc Linux/macOS/WSL:
bash ./export_dashboard_png.sh
```
File `dashboard_red.png` sẽ được lưu ngay trong thư mục này để nộp lên LMS.

## Chạy unit test không cần Docker
```bash
pytest -v
```
