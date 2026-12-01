# BTVN Bài 2 — Hardening Social Network API (Buổi 6) với 4 lớp bảo vệ

## Yêu cầu (Slide 23)
> Lấy code từ bài tập Buổi 6 (API có auth + CRUD), thêm `Talisman` + `Flask-Limiter` + input validate. Chạy `curl` chứng minh 4 lớp protection đều hoạt động.

## Kế thừa từ Buổi 6
Dựa trực tiếp trên thiết kế tại [`../../api_session_06/openapi.yaml`](../../api_session_06/openapi.yaml) và danh sách rủi ro tại [`../../api_session_06/SecurityAudit.md`](../../api_session_06/SecurityAudit.md):
- **Auth**: `POST /auth/login` (cấp `access_token` + `refresh_token`), `POST /auth/refresh` (xoay vòng token & thu hồi token cũ chống replay).
- **Posts CRUD**: `GET /posts`, `POST /posts`, `GET /posts/<id>`, `PATCH /posts/<id>`, `DELETE /posts/<id>` hỗ trợ `visibility` (`public`, `followers`, `private`).
- **RFC 9457 Errors**: trả `application/problem+json` rõ ràng, không rò rỉ stack trace.

## 4 lớp bảo vệ đã tích hợp
| Lớp | Công nghệ / Cơ chế | Bảo vệ khỏi rủi ro |
|-----|--------------------|--------------------|
| **1. Secrets & Auth Hardening** | `os.environ["JWT_SECRET"]`, `REFRESH_SECRET`, `DEBUG=False`, password hashing (`werkzeug.security`), refresh token rotation | Lộ secret trên Git, lộ mật khẩu plain-text, account enumeration, dùng lại refresh token bị đánh cắp |
| **2. HTTPS & Security Headers** | `Flask-Talisman` (`force_https=True`, HSTS `max-age=31536000; includeSubDomains`, `CSP: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`) + `Cache-Control: no-store` | Downgrade HTTP, MIME sniffing, clickjacking, cache phản hồi nhạy cảm trên proxy/browser |
| **3. Rate Limiting** | `Flask-Limiter` (`headers_enabled=True`): `5/minute;20/hour` theo **IP** cho `/auth/login`, `10/minute` theo **JWT `sub`** cho `POST/PATCH/DELETE /posts` | Brute-force mật khẩu, lạm dụng tạo spam (OWASP API4) |
| **4. Input Validation + JWT + BOLA** | Marshmallow (`unknown=RAISE`), kiểm tra `Content-Type: application/json` (`415`), `MAX_CONTENT_LENGTH=64KB`, SQLAlchemy parameterized ORM, kiểm tra quyền sở hữu `post.author_id == g.user["sub"]` | Mass assignment (OWASP API3), SQL injection, BOLA xem/sửa/xóa bài của người khác (OWASP API1) |

## Cách chạy và kiểm thử `curl`
```bash
# Chạy unit tests
pytest -v

# Chạy kịch bản curl chứng minh đủ 4 lớp (Windows PowerShell)
powershell -ExecutionPolicy Bypass -File .\verify_curl.ps1

# Hoặc trên Linux / macOS / WSL (sau khi khởi động python app.py)
bash ./verify_curl.sh
```
