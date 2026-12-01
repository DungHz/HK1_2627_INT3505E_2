# Phần 2 · Thực hành 5.4 — Thêm 4 lớp bảo vệ vào Flask API

## Mục tiêu
Nâng cấp từ [`app_v0.py`](./app_v0.py) (chỉ có `POST /items` trả JSON cố định) lên [`app_secure.py`](./app_secure.py) với đủ **4 lớp bảo vệ** và lưu dữ liệu vào **SQLite DB thật** dùng parameterized SQL (kết hợp bài học Slide 12):

1. **Secrets từ environment**: `JWT_SECRET`, `DATABASE_URL` đọc bắt buộc qua `os.environ[...]`, `DEBUG=False`, không hardcode secret, không commit `.env`.
2. **HTTPS & Security Headers (`Flask-Talisman`)**: `force_https=True`, `Strict-Transport-Security`, `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`.
3. **Rate Limiting (`Flask-Limiter`)**: phân biệt key theo `u:<sub đã verify>` hoặc `ip:<remote_addr>`, hỗ trợ Redis (`RATELIMIT_STORAGE_URI=redis://redis:6379`) hoặc `memory://` khi chạy cục bộ, bật `headers_enabled=True`.
4. **JWT Authentication + Input Validation + Parameterized SQL**: decorator áp dụng đúng thứ tự `@limiter.limit("10/minute")` → `@jwt_required` → handler; từ chối token thiếu/sai chữ ký/hết hạn (`401`); kiểm tra `name` hợp lệ (`1..64` ký tự, `400`); dùng `?` placeholder chống SQL injection.

## Cấu trúc thư mục
- [`app_v0.py`](./app_v0.py): Bản gốc chưa bảo vệ.
- [`app_secure.py`](./app_secure.py): Bản hoàn chỉnh 4 lớp bảo vệ + SQLite DB thật.
- [`gen_token.py`](./gen_token.py): Script sinh JWT hợp lệ / hết hạn / sai chữ ký để test `curl`.
- [`verify_curl.ps1`](./verify_curl.ps1) & [`curl_verification.log`](./curl_verification.log): Kịch bản và bằng chứng chạy `curl` thực tế (401, 400, 201, SQLi 404, 429).
- [`tests/test_security.py`](./tests/test_security.py): Bộ test tự động `pytest`.
- [`docker-compose.yml`](./docker-compose.yml): Cấu hình chạy kèm Redis backend.

## Cách chạy và kiểm thử
```bash
# Chạy pytest
pytest -v

# Chạy kịch bản curl thực tế trên Windows PowerShell
./verify_curl.ps1
```
