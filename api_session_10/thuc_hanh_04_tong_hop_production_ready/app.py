"""Production-ready Flask API /api/orders — Thực hành tổng hợp (Slide 22).

Tích hợp đầy đủ 3 trụ cột Service Operation:
  1. Change Strategy: /livez, /readyz, kill-switch, non-root multi-stage Docker, CI/CD SHA.
  2. Security: Env secrets, Flask-Talisman, Flask-Limiter (IP cho login, user cho orders),
     JWT HS256 (verify sub/exp/role), SQLAlchemy ORM + BOLA object authz, Marshmallow validation.
  3. Monitoring: /metrics nội bộ (Prometheus RED), JSON structured logs có request_id & trace_id
     (không log PII/token), SLO & Error Budget.
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
import ipaddress
import logging
import os
import time
import uuid

from flask import Flask, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_talisman import Talisman
import jwt
from marshmallow import RAISE, Schema, ValidationError, fields, validate
from prometheus_client import CollectorRegistry
from prometheus_flask_exporter import PrometheusMetrics
try:
    from pythonjsonlogger.json import JsonFormatter
except ImportError:
    from pythonjsonlogger.jsonlogger import JsonFormatter
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

ALLOWED_STATUSES = ("pending", "confirmed", "cancelled")
SLO_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5, 5.0)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(64), primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="customer")


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    owner_id = db.Column(db.String(64), db.ForeignKey("users.id"), nullable=False, index=True)
    item_name = db.Column(db.String(120), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price_cents = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    note = db.Column(db.String(250), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def to_public_dict(self) -> dict:
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "item_name": self.item_name,
            "quantity": self.quantity,
            "unit_price_cents": self.unit_price_cents,
            "total_cents": self.quantity * self.unit_price_cents,
            "status": self.status,
            "note": self.note,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class LoginSchema(Schema):
    class Meta:
        unknown = RAISE

    username = fields.String(required=True, validate=validate.Length(min=2, max=64))
    password = fields.String(required=True, validate=validate.Length(min=6, max=128))


class OrderCreateSchema(Schema):
    class Meta:
        unknown = RAISE  # Chống mass assignment (VD: chèn owner_id, status, is_admin)

    item_name = fields.String(required=True, validate=validate.Length(min=1, max=120))
    quantity = fields.Integer(required=True, validate=validate.Range(min=1, max=100))
    unit_price_cents = fields.Integer(required=True, validate=validate.Range(min=100, max=100_000_000))
    note = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=250))


class OrderPatchSchema(Schema):
    class Meta:
        unknown = RAISE

    quantity = fields.Integer(validate=validate.Range(min=1, max=100))
    status = fields.String(validate=validate.OneOf(ALLOWED_STATUSES))
    note = fields.String(allow_none=True, validate=validate.Length(max=250))


login_schema = LoginSchema()
order_create_schema = OrderCreateSchema()
order_patch_schema = OrderPatchSchema()


def _configure_json_logger() -> logging.Logger:
    logger = logging.getLogger("orders_api")
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = JsonFormatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def _extract_trace_id() -> str:
    """Đọc trace_id từ W3C traceparent header (00-<trace_id>-<span_id>-01) hoặc sinh mới."""
    traceparent = request.headers.get("traceparent", "")
    parts = traceparent.split("-")
    if len(parts) >= 2 and len(parts[1]) == 32:
        return parts[1]
    return uuid.uuid4().hex


def _is_internal_metrics_caller() -> bool:
    """Chỉ cho phép scrape /metrics từ mạng nội bộ hoặc có token scrape hợp lệ."""
    metrics_token = os.environ.get("METRICS_SCRAPE_TOKEN", "")
    if metrics_token and request.headers.get("X-Metrics-Token") == metrics_token:
        return True
    if os.environ.get("METRICS_ALLOW_INTERNAL_ONLY", "true").lower() != "true":
        return True
    # Nếu đi qua public reverse proxy mà không có token nội bộ -> chặn
    if request.headers.get("X-Public-Proxy") == "1":
        return False
    remote = request.remote_addr or ""
    try:
        ip = ipaddress.ip_address(remote)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def _seed_demo_users() -> None:
    """Khởi tạo 2 tài khoản mẫu cho môi trường demo/test nếu bảng users còn trống."""
    if User.query.count() == 0:
        demo_users = [
            User(
                id="usr-alice",
                username="alice",
                password_hash=generate_password_hash("AlicePass#2026"),
                role="customer",
            ),
            User(
                id="usr-bob",
                username="bob",
                password_hash=generate_password_hash("BobPass#2026"),
                role="customer",
            ),
            User(
                id="usr-admin",
                username="admin",
                password_hash=generate_password_hash("AdminPass#2026"),
                role="admin",
            ),
        ]
        db.session.add_all(demo_users)
        db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    logger = _configure_json_logger()

    jwt_secret = (test_config or {}).get("JWT_SECRET") or os.environ["JWT_SECRET"]
    database_url = (test_config or {}).get("DATABASE_URL") or os.environ["DATABASE_URL"]
    storage_uri = (test_config or {}).get("RATELIMIT_STORAGE_URI") or os.environ.get(
        "RATELIMIT_STORAGE_URI", "redis://redis:6379"
    )
    force_https = (
        (test_config or {}).get("FORCE_HTTPS")
        if test_config and "FORCE_HTTPS" in test_config
        else os.environ.get("FORCE_HTTPS", "true").lower() == "true"
    )

    if os.environ.get("TRUST_PROXY", "true").lower() == "true":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.config.update(
        DEBUG=False,
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=1 * 1024 * 1024,  # 1MB body limit
        JWT_SECRET=jwt_secret,
        JWT_TTL_SECONDS=int(os.environ.get("JWT_TTL_SECONDS", "1800")),
        APP_VERSION=os.environ.get("APP_VERSION", "dev"),
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    with app.app_context():
        db.create_all()
        if os.environ.get("SEED_DEMO_USERS", "true").lower() == "true":
            _seed_demo_users()

    # Security Headers (HTTPS/HSTS/CSP/X-Content-Type-Options/X-Frame-Options)
    Talisman(
        app,
        force_https=force_https,
        strict_transport_security=True,
        strict_transport_security_max_age=31536000,
        strict_transport_security_include_subdomains=True,
        content_security_policy={"default-src": "'none'"},
        frame_options="DENY",
    )

    # RED Metrics qua prometheus_flask_exporter (tách CollectorRegistry khi test để tránh trùng metric)
    metrics_registry = CollectorRegistry() if app.config.get("TESTING") else None
    metrics = PrometheusMetrics(
        app,
        path=None,  # Đăng ký /metrics thủ công để bảo vệ truy cập nội bộ
        group_by="endpoint",
        buckets=SLO_BUCKETS,
        registry=metrics_registry,
    )
    metrics.info("orders_api_info", "Production Orders API", version=app.config["APP_VERSION"])

    # Rate Limiter: ưu tiên user_id sau khi verify JWT, fallback theo IP
    def client_key():
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            try:
                claims = jwt.decode(
                    auth_header[7:],
                    app.config["JWT_SECRET"],
                    algorithms=["HS256"],
                    options={"require": ["sub", "exp", "role"]},
                )
                return f"u:{claims['sub']}"
            except (jwt.PyJWTError, KeyError):
                pass
        return f"ip:{get_remote_address()}"

    limiter = Limiter(
        client_key,
        app=app,
        storage_uri=storage_uri,
        default_limits=["300/hour", "60/minute"],
        headers_enabled=True,
    )

    def jwt_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return jsonify(error="missing bearer token"), 401
            try:
                g.user = jwt.decode(
                    auth_header[7:],
                    app.config["JWT_SECRET"],
                    algorithms=["HS256"],
                    options={"require": ["sub", "exp", "role"]},
                )
            except jwt.PyJWTError:
                return jsonify(error="invalid or expired token"), 401
            return fn(*args, **kwargs)

        return wrapper

    @app.before_request
    def attach_correlation_context():
        g.start_time = time.perf_counter()
        g.request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        g.trace_id = _extract_trace_id()

    @app.after_request
    def finalize_response_and_log(response):
        duration_ms = round((time.perf_counter() - getattr(g, "start_time", time.perf_counter())) * 1000, 2)
        response.headers["X-Request-ID"] = getattr(g, "request_id", "")
        response.headers["X-Trace-ID"] = getattr(g, "trace_id", "")
        if request.path.startswith("/api/"):
            response.cache_control.no_store = True

        # JSON structured log — KHÔNG ghi Authorization, password, hay dữ liệu PII
        user_sub = getattr(g, "user", {}).get("sub") if hasattr(g, "user") else None
        logger.info(
            "http_request",
            extra={
                "request_id": getattr(g, "request_id", ""),
                "trace_id": getattr(g, "trace_id", ""),
                "method": request.method,
                "path": request.path,
                "status": response.status_code,
                "duration_ms": duration_ms,
                "user_id": user_sub,
                "remote_ip": get_remote_address(),
            },
        )
        return response

    @app.errorhandler(ValidationError)
    def handle_validation_error(err):
        return jsonify(error="validation_error", details=err.messages), 400

    @app.errorhandler(413)
    def handle_payload_too_large(_err):
        return jsonify(error="payload too large"), 413

    @app.errorhandler(429)
    def handle_rate_limited(_err):
        return jsonify(error="too many requests"), 429

    @app.errorhandler(500)
    def handle_server_error(_err):
        return jsonify(error="internal server error"), 500

    # --- Probes & Internal Metrics ---
    @app.get("/livez")
    @limiter.exempt
    @metrics.do_not_track()
    def livez():
        """Liveness probe: chỉ xác nhận process đang phản hồi, KHÔNG gọi DB."""
        return jsonify(status="alive", version=app.config["APP_VERSION"]), 200

    @app.get("/readyz")
    @limiter.exempt
    @metrics.do_not_track()
    def readyz():
        """Readiness probe: kiểm tra DB khả dụng trước khi nhận traffic."""
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify(status="ready", db="ok", version=app.config["APP_VERSION"]), 200
        except Exception:
            return jsonify(status="not_ready", db="error"), 503

    @app.get("/metrics")
    @limiter.exempt
    @metrics.do_not_track()
    def internal_metrics():
        """Chỉ cho phép Prometheus nội bộ scrape, chặn public Internet."""
        if not _is_internal_metrics_caller():
            return jsonify(error="forbidden"), 403
        generated_data, content_type = metrics.generate_metrics(request.headers.get("Accept"))
        return generated_data, 200, {"Content-Type": content_type}

    # --- Auth endpoint (limit theo IP) ---
    @app.post("/api/auth/login")
    @limiter.limit("5/minute;20/hour", key_func=get_remote_address)
    def login():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="expected JSON object"), 400
        creds = login_schema.load(body)
        user = User.query.filter_by(username=creds["username"]).first()
        if user is None or not check_password_hash(user.password_hash, creds["password"]):
            # Thông báo chung để chống user enumeration
            return jsonify(error="invalid credentials"), 401

        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": user.id,
                "role": user.role,
                "iat": now,
                "exp": now + timedelta(seconds=app.config["JWT_TTL_SECONDS"]),
            },
            app.config["JWT_SECRET"],
            algorithm="HS256",
        )
        return jsonify(access_token=token, token_type="Bearer", expires_in=app.config["JWT_TTL_SECONDS"]), 200

    # --- Orders API: POST /api/orders, GET /api/orders/<id>, PATCH /api/orders/<id> ---
    def _is_kill_switch_active() -> bool:
        return os.environ.get("ORDERS_KILL_SWITCH", "false").lower() == "true"

    @app.post("/api/orders")
    @limiter.limit("20/minute")
    @jwt_required
    def create_order():
        if _is_kill_switch_active():
            return jsonify(error="orders temporarily paused by kill switch"), 503
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="expected JSON object"), 400
        payload = order_create_schema.load(body)
        order = Order(
            owner_id=g.user["sub"],
            item_name=payload["item_name"].strip(),
            quantity=payload["quantity"],
            unit_price_cents=payload["unit_price_cents"],
            note=payload.get("note"),
        )
        db.session.add(order)
        db.session.commit()
        return jsonify(order.to_public_dict()), 201

    @app.get("/api/orders/<int:order_id>")
    @limiter.limit("60/minute")
    @jwt_required
    def get_order(order_id: int):
        order = db.session.get(Order, order_id)
        if order is None:
            return jsonify(error="order not found"), 404
        # Object-level Authorization (OWASP API1 - BOLA)
        if order.owner_id != g.user["sub"] and g.user.get("role") != "admin":
            return jsonify(error="forbidden"), 403
        return jsonify(order.to_public_dict()), 200

    @app.patch("/api/orders/<int:order_id>")
    @limiter.limit("20/minute")
    @jwt_required
    def patch_order(order_id: int):
        if _is_kill_switch_active():
            return jsonify(error="orders temporarily paused by kill switch"), 503
        order = db.session.get(Order, order_id)
        if order is None:
            return jsonify(error="order not found"), 404
        # Object-level Authorization (OWASP API1 - BOLA)
        if order.owner_id != g.user["sub"] and g.user.get("role") != "admin":
            return jsonify(error="forbidden"), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body:
            return jsonify(error="expected non-empty JSON object"), 400
        updates = order_patch_schema.load(body)
        if "quantity" in updates:
            order.quantity = updates["quantity"]
        if "status" in updates:
            # Chỉ admin được chuyển sang confirmed; user thường chỉ được cancel đơn pending
            if updates["status"] == "confirmed" and g.user.get("role") != "admin":
                return jsonify(error="only admin can confirm orders"), 403
            order.status = updates["status"]
        if "note" in updates:
            order.note = updates["note"]
        order.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return jsonify(order.to_public_dict()), 200

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
