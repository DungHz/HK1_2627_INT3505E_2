# Buổi 10 – Service Operation: Thực hành & Bài tập về nhà

## Tổng quan

Thư mục `api_session_10/` chứa **4 bài thực hành trên lớp** và **3 bài tập về nhà** của Buổi 10 (Service Operation: Change Strategy, Security và Monitoring), mỗi bài nằm trong một folder độc lập kèm mã nguồn, `Dockerfile` / `docker-compose.yml`, bộ test `pytest`, kịch bản kiểm thử và `README.md` riêng.

## Cấu trúc thư mục

```text
api_session_10/
├── README.md                                  ← (file này)
│
├── thuc_hanh_01_cicd_flask/                   ← TH 4.1: CI/CD cơ bản cho Flask API trên VM Ubuntu
├── thuc_hanh_02_security_4_layers/            ← TH 5.4: Thêm 4 lớp bảo vệ vào Flask API
├── thuc_hanh_03_monitoring_red/               ← TH 6.2: Lộ RED metrics với prometheus_flask_exporter
├── thuc_hanh_04_tong_hop_production_ready/    ← TH tổng hợp: Production-ready Orders API (/api/orders)
│
├── btvn_01_dockerfile_github_actions/         ← BTVN 1: Dockerfile + GitHub Actions tag theo Git SHA
├── btvn_02_session6_security_4_layers/        ← BTVN 2: API Buổi 6 (Auth + CRUD) + 4 lớp bảo vệ + curl
└── btvn_03_prometheus_grafana_red/            ← BTVN 3: Prometheus + Grafana 4 panel RED + Alert + PNG
```

## Bảng phân bổ Port

| Folder | Flask / Edge Port | Prometheus | Grafana | Redis | PostgreSQL |
|--------|-------------------|------------|---------|-------|------------|
| `thuc_hanh_01_cicd_flask` | 8000 | – | – | – | – |
| `thuc_hanh_02_security_4_layers` | 8000 (Docker) / 5054 (local) | – | – | 6379 | – |
| `thuc_hanh_03_monitoring_red` | 8000 | 9090 | 3000 | internal | – |
| `thuc_hanh_04_tong_hop_production_ready` | 80 / 443 (Nginx) | 127.0.0.1:9090 | 127.0.0.1:3000 | internal | internal |
| `btvn_01_dockerfile_github_actions` | 8000 | – | – | – | – |
| `btvn_02_session6_security_4_layers` | 5062 (local) | – | – | – | – |
| `btvn_03_prometheus_grafana_red` | 8000 | 9090 | 3000 | – | – |

> *Các bài dùng Docker Compose chia sẻ cùng bộ port chuẩn (`8000`, `9090`, `3000`). Hãy chạy `docker compose down` ở bài trước rồi mới bật bài tiếp theo để tránh xung đột port.*

## Hướng dẫn chạy từng bài

### Thực hành 4.1 – CI/CD Flask API
```bash
cd thuc_hanh_01_cicd_flask
pip install -r requirements.txt
python app.py                    # http://localhost:8000
pytest -v
curl -i http://localhost:8000/healthz
curl -i http://localhost:8000/readyz
```

### Thực hành 5.4 – Security 4 Layers
```bash
cd thuc_hanh_02_security_4_layers
pytest -v
# Kiểm thử thực tế bằng curl (302 HTTPS, 401, 400, 201, SQLi 404, 429) — Windows PowerShell:
powershell -ExecutionPolicy Bypass -File .\verify_curl.ps1
# Hoặc chạy kèm Redis bằng Docker Compose:
docker compose up --build        # http://localhost:8000
```

### Thực hành 6.2 – Prometheus RED Metrics
```bash
cd thuc_hanh_03_monitoring_red
pytest -v
docker compose up -d --build
curl -i http://localhost:8000/health
curl -X POST http://localhost:8000/orders -H "Content-Type: application/json" -d '{}'
# Prometheus UI: http://localhost:9090
# Grafana UI:    http://localhost:3000 (admin / admin)
```

### Thực hành Tổng hợp – Production Orders API
```bash
cd thuc_hanh_04_tong_hop_production_ready
pytest -v
bandit -q -r app.py gunicorn.conf.py
# Chạy full stack (cần tạo .env từ .env.example và đặt chứng chỉ TLS vào nginx/certs/):
cp .env.example .env
docker compose up -d --build
# Edge HTTPS:  https://localhost/livez  &  https://localhost/readyz
# Prometheus:  http://127.0.0.1:9090
# Grafana:     http://127.0.0.1:3000
```

### BTVN 1 – Dockerfile & GitHub Actions (Git SHA Tag)
```bash
cd btvn_01_dockerfile_github_actions
pytest -v
docker build --build-arg APP_VERSION=$(git rev-parse --short HEAD) -t btvn1-api .
docker run --rm -p 8000:8000 btvn1-api
curl -i http://localhost:8000/healthz
```

### BTVN 2 – API Buổi 6 (Auth + CRUD) & 4 Lớp Bảo Vệ
```bash
cd btvn_02_session6_security_4_layers
pytest -v
# Kiểm thử curl chứng minh đủ 4 lớp bảo vệ (Talisman, Limiter, Validation, JWT/BOLA):
powershell -ExecutionPolicy Bypass -File .\verify_curl.ps1
# Hoặc trên Linux/macOS/WSL (sau khi khởi động python app.py):
bash verify_curl.sh
```

### BTVN 3 – Prometheus + Grafana 4 Panel RED + Alert + Xuất PNG
```bash
cd btvn_03_prometheus_grafana_red
docker compose up -d --build
python load_generator.py --url http://127.0.0.1:8000 --duration 90
# Prometheus: http://localhost:9090/targets  &  http://localhost:9090/alerts
# Grafana:    http://localhost:3000 (admin / admin)
# Dashboard:  "BTVN 03 - RED" → "Flask API — RED Monitoring Dashboard (4 Panels)"
# Xuất ảnh PNG tự động (Windows PowerShell / Bash):
powershell -ExecutionPolicy Bypass -File .\export_dashboard_png.ps1
# hoặc: bash export_dashboard_png.sh
```

## Dọn dẹp
```bash
# Dừng tất cả các Docker Compose stack đang chạy
cd thuc_hanh_02_security_4_layers && docker compose down
cd ../thuc_hanh_03_monitoring_red && docker compose down
cd ../thuc_hanh_04_tong_hop_production_ready && docker compose down -v
cd ../btvn_03_prometheus_grafana_red && docker compose down
```
