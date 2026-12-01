# BTVN Bài 1 — Dockerfile + GitHub Actions Workflow (Tag Image bằng Git SHA)

## Yêu cầu (Slide 23)
> Viết `Dockerfile` + GitHub Actions workflow cho một Flask API bất kỳ. Tag image bằng git SHA. Nộp `.github/workflows/*.yml` chạy được trong repo GitHub cá nhân.

## Cấu trúc thư mục
- [`app.py`](./app.py): Flask Tasks API (`/healthz`, `/readyz`, CRUD `/api/tasks`) đọc phiên bản `APP_VERSION` từ build-arg Git SHA.
- [`Dockerfile`](./Dockerfile): Multi-stage (`python:3.12-slim` → `/opt/venv`), chạy non-root (`USER 65532:65532`) bằng `gunicorn`, có `HEALTHCHECK` và `LABEL org.opencontainers.image.revision`.
- [`.github/workflows/flask-ci-ghcr.yml`](./.github/workflows/flask-ci-ghcr.yml): Workflow chạy ngay trên repo GitHub cá nhân bằng `GITHUB_TOKEN` mặc định (không cần thêm secret ngoài):
  1. **Job `test`**: cài dependencies → `flake8` → `pytest -v`.
  2. **Job `build-and-publish`**:
     - Build image và tag theo **Git SHA đầy đủ** (`ghcr.io/<owner>/<repo>:${{ github.sha }}`) và **short SHA** (`sha-<7chars>`), không phụ thuộc tag `latest`.
     - **Smoke-test container ngay trong CI**: chạy container và kiểm tra `GET /healthz` trả đúng `${{ github.sha }}`.
     - Khi push vào `main`: đăng nhập `ghcr.io` bằng `secrets.GITHUB_TOKEN` và push image + in ra `RepoDigests`.
- [`tests/test_app.py`](./tests/test_app.py): Bộ unit test `pytest`.

## Cách sử dụng trên repo GitHub cá nhân
1. Đẩy thư mục này thành root của repo cá nhân (hoặc đặt `.github/workflows/flask-ci-ghcr.yml` tại thư mục gốc repo và thêm `working-directory` nếu để trong thư mục con).
2. Vào **Settings → Actions → General → Workflow permissions**, đảm bảo bật **Read and write permissions** (hoặc dùng `permissions: packages: write` đã khai báo trong YAML).
3. Push commit lên nhánh `main` → kiểm tra tab **Actions** và mục **Packages** trên GitHub để thấy image gắn tag `<git_sha>`.

## Chạy thử cục bộ
```bash
pytest -v
SHA=$(git rev-parse HEAD)
docker build --build-arg APP_VERSION=$SHA -t flask-tasks-api:$SHA .
docker run --rm -p 8000:8000 flask-tasks-api:$SHA
curl -s http://127.0.0.1:8000/healthz
```
