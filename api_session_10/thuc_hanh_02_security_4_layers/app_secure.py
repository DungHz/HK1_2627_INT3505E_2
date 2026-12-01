"""Phần 2 · Thực hành 5.4: Flask API với 4 lớp bảo vệ hoàn chỉnh.

4 lớp bảo vệ:
  (1) Secrets từ environment (JWT_SECRET, DATABASE_URL), DEBUG=False
  (2) HTTPS / Security Headers qua Flask-Talisman + Cache-Control: no-store
  (3) Rate-limit qua Flask-Limiter theo user_id (JWT đã verify) hoặc IP
  (4) JWT authentication decorator + input validation + parameterized SQLite DB
"""

from contextlib import closing
from functools import wraps
import os
import sqlite3

from flask import Flask, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
import jwt
from werkzeug.middleware.proxy_fix import ProxyFix


def _resolve_sqlite_path(database_url: str) -> str:
    if database_url.startswith("sqlite:///"):
        return database_url[len("sqlite:///") :]
    return database_url


def _init_db(db_path: str) -> None:
    if db_path != ":memory:":
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner_sub TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def create_app() -> Flask:
    app = Flask(__name__)

    # (1) Secrets từ environment — fail-fast nếu thiếu cấu hình bắt buộc
    jwt_secret = os.environ["JWT_SECRET"]
    db_url = os.environ["DATABASE_URL"]
    db_path = _resolve_sqlite_path(db_url)
    storage_uri = os.environ.get("RATELIMIT_STORAGE_URI", "redis://redis:6379")
    force_https = os.environ.get("FORCE_HTTPS", "true").lower() == "true"

    # Cho phép nhận diện X-Forwarded-Proto từ reverse proxy (Nginx/TLS terminator)
    if os.environ.get("TRUST_PROXY", "true").lower() == "true":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.config["DEBUG"] = False
    app.config["JWT_SECRET"] = jwt_secret
    app.config["DB_PATH"] = db_path
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64KB chống payload lớn bất thường

    _init_db(db_path)

    # (2) HTTPS / security headers qua Flask-Talisman
    Talisman(
        app,
        force_https=force_https,
        strict_transport_security=True,
        strict_transport_security_max_age=31536000,
        strict_transport_security_include_subdomains=True,
        content_security_policy={"default-src": "'none'"},
        frame_options="DENY",
    )

    @app.after_request
    def protect_sensitive(resp):
        if request.path.startswith("/items") or request.path == "/api/me":
            resp.cache_control.no_store = True
        return resp

    # (3) Rate-limit: user đã verify hoặc IP
    def client_key():
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            try:
                claims = jwt.decode(
                    auth_header[7:],
                    jwt_secret,
                    algorithms=["HS256"],
                    options={"require": ["sub", "exp"]},
                )
                return "u:" + str(claims["sub"])
            except (jwt.PyJWTError, KeyError):
                pass
        return "ip:" + get_remote_address()

    limiter = Limiter(
        client_key,
        app=app,
        storage_uri=storage_uri,
        default_limits=["200/hour", "60/minute"],
        headers_enabled=True,
    )

    # (4) Decorator: reject missing / invalid / expired JWT
    def jwt_required(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return jsonify(err="missing token"), 401
            try:
                g.user = jwt.decode(
                    auth_header[7:],
                    jwt_secret,
                    algorithms=["HS256"],
                    options={"require": ["sub", "exp"]},
                )
            except jwt.PyJWTError:
                return jsonify(err="invalid token"), 401
            return f(*args, **kwargs)

        return wrapped

    @app.errorhandler(429)
    def too_many(_err):
        return jsonify(err="too many requests"), 429

    @app.errorhandler(500)
    def internal_error(_err):
        # Không trả stack trace cho client (OWASP API8)
        return jsonify(err="internal server error"), 500

    @app.get("/healthz")
    @limiter.exempt
    def healthz():
        return jsonify(status="ok"), 200

    # Endpoint hoàn chỉnh — thứ tự decorator: @limiter.limit -> @jwt_required -> handler
    @app.post("/items")
    @limiter.limit("10/minute")
    @jwt_required
    def create_item():
        body = request.get_json(silent=True)
        name = body.get("name") if isinstance(body, dict) else None
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
            return jsonify(err="invalid name"), 400
        clean_name = name.strip()

        # Thay id giả lập bằng SQLite DB thật dùng parameterized query
        with closing(sqlite3.connect(db_path)) as conn:
            cur = conn.execute(
                "INSERT INTO items (name, owner_sub) VALUES (?, ?)",
                (clean_name, str(g.user["sub"])),
            )
            conn.commit()
            item_id = cur.lastrowid

        return jsonify(id=item_id, name=clean_name, owner=g.user["sub"]), 201

    @app.get("/items")
    @limiter.limit("30/minute")
    @jwt_required
    def list_items():
        # BOLA protection: chỉ trả items thuộc user đã xác thực
        with closing(sqlite3.connect(db_path)) as conn:
            rows = conn.execute(
                "SELECT id, name, owner_sub FROM items WHERE owner_sub = ? ORDER BY id",
                (str(g.user["sub"]),),
            ).fetchall()
        return (
            jsonify(
                items=[{"id": r[0], "name": r[1], "owner": r[2]} for r in rows]
            ),
            200,
        )

    @app.get("/items/by-name")
    @limiter.limit("30/minute")
    @jwt_required
    def find_item_by_name():
        """Minh họa Slide 12: Parameterized query chống SQL injection."""
        name = request.args.get("name", "").strip()
        if not 1 <= len(name) <= 64:
            return jsonify(err="bad name"), 400
        with closing(sqlite3.connect(db_path)) as conn:
            row = conn.execute(
                "SELECT id, name FROM items WHERE name = ? AND owner_sub = ?",
                (name, str(g.user["sub"])),
            ).fetchone()
        if row is None:
            return jsonify(err="not found"), 404
        return jsonify(id=row[0], name=row[1]), 200

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5054")),
        debug=False,
    )
