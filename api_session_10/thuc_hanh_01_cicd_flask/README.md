# Phần 1 · Thực hành 4.1 — Dựng CI/CD cho Flask API trên VM Ubuntu

## Mục tiêu
Xây dựng pipeline CI/CD đầy đủ cho một Flask API có endpoint `GET /healthz` (và `GET /readyz`) theo quy trình:
`Commit lên main` → `pytest` → `Build & Push Docker image (tag theo Git SHA lên GHCR)` → `Deploy qua SSH với readiness check & auto-rollback`.

## Cấu trúc thư mục
- [`app.py`](./app.py): Flask API có `/healthz` (liveness), `/readyz` (readiness, hỗ trợ `SIMULATE_NOT_READY=1` để test rollback), `/api/info`, `/api/items`.
- [`Dockerfile`](./Dockerfile): Multi-stage build với `python:3.12-slim`, cài dependency vào `/opt/venv`, chạy non-root (`USER 65532:65532`) bằng `gunicorn`.
- [`.github/workflows/ci.yml`](./.github/workflows/ci.yml): Workflow 3 job `test` → `publish` (GHCR, tag `${{ github.sha }}`) → `deploy` (`appleboy/ssh-action@v1`, `environment: production`).
- [`deploy.sh`](./deploy.sh): Script triển khai trên VM Ubuntu tại `/opt/api/deploy.sh`, tự động kiểm tra `/healthz` + `/readyz` và **rollback** về SHA trước đó nếu bản mới lỗi.
- [`tests/test_app.py`](./tests/test_app.py): Bộ test `pytest` cho các endpoint health/readiness/smoke.

## 4 nguyên tắc đã áp dụng
1. **Image định danh bằng SHA/digest**: Không dùng tag `latest`; build truyền `APP_VERSION=${{ github.sha }}` để truy vết version đang chạy.
2. **Gunicorn có trong `requirements.txt`**: Không dùng Flask dev server trong production container.
3. **VM có quyền đọc GHCR**: `deploy.sh` hỗ trợ đăng nhập GHCR (PAT `read:packages`) trước khi `docker pull`.
4. **Readiness & Rollback**: `deploy.sh` lưu `current_sha`, kiểm tra `/healthz` + `/readyz` sau khi chạy container mới; nếu fail sẽ tự động chạy lại container của `PREV_SHA` và trả exit code != 0.

## Chạy và kiểm thử cục bộ
```bash
# Chạy unit test
pytest -v

# Build và chạy container cục bộ với tag Git SHA
SHA=$(git rev-parse --short HEAD)
docker build --build-arg APP_VERSION=$SHA -t flask-cicd-demo:$SHA .
docker run --rm -p 8000:8000 flask-cicd-demo:$SHA

# Kiểm thử endpoint
curl -i http://127.0.0.1:8000/healthz
curl -i http://127.0.0.1:8000/readyz
```

## Cấu hình GitHub Secrets khi nối VM Ubuntu thật
Trong **GitHub Repo → Settings → Secrets and variables → Actions** và **Environments → production**:
- `PROD_HOST`: IP / domain của VM Ubuntu
- `PROD_USER`: user SSH có quyền chạy Docker
- `SSH_KEY`: private key SSH để kết nối tới VM
- Trên VM: đặt `deploy.sh` tại `/opt/api/deploy.sh`, cấp `chmod +x /opt/api/deploy.sh` và `docker login ghcr.io`.
