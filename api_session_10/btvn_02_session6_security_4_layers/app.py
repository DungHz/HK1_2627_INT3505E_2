"""BTVN Bài 2: Social Network API (từ Buổi 6: Auth + Posts CRUD) tích hợp 4 lớp bảo vệ.

Kế thừa trực tiếp từ api_session_06/openapi.yaml và api_session_06/SecurityAudit.md:
  - Endpoints: POST /auth/login, POST /auth/refresh, CRUD /posts (/posts, /posts/<id>)
  - Lỗi chuẩn RFC 9457 (application/problem+json)
  - 4 lớp bảo vệ:
      (1) Env Secrets + scrypt/pbkdf2 password hash + DEBUG=False + refresh token rotation
      (2) Flask-Talisman (HTTPS/HSTS, CSP, nosniff, X-Frame-Options: DENY, Cache-Control: no-store)
      (3) Flask-Limiter (IP limit cho /auth/*, user_id limit cho /posts CRUD, headers_enabled=True)
      (4) Marshmallow input validation (unknown=RAISE chống mass assignment) + JWT + BOLA authz + ORM SQL
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
import os
import uuid

from flask import Flask, Response, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_talisman import Talisman
import jwt
from marshmallow import RAISE, Schema, ValidationError, fields, validate
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
VISIBILITY_CHOICES = ("public", "followers", "private")


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(64), primary_key=True)
    username = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)


class RefreshTokenRecord(db.Model):
    __tablename__ = "refresh_tokens"

    jti = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey("users.id"), nullable=False, index=True)
    revoked = db.Column(db.Boolean, nullable=False, default=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)


class Post(db.Model):
    __tablename__ = "posts"

    id = db.Column(db.String(64), primary_key=True, default=lambda: f"post-{uuid.uuid4().hex[:12]}")
    author_id = db.Column(db.String(64), db.ForeignKey("users.id"), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    visibility = db.Column(db.String(20), nullable=False, default="public")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        # Chỉ trả các trường cần thiết theo OpenAPI Buổi 6 (tránh excessive data exposure)
        return {
            "id": self.id,
            "author_id": self.author_id,
            "content": self.content,
            "visibility": self.visibility,
            "created_at": self.created_at.isoformat(),
        }


# --- Lớp 4a: Input Validation Schemas (Marshmallow, unknown=RAISE chống mass assignment) ---
class LoginSchema(Schema):
    class Meta:
        unknown = RAISE

    username = fields.String(required=True, validate=validate.Length(min=1, max=254))
    password = fields.String(required=True, validate=validate.Length(min=1, max=128))


class RefreshSchema(Schema):
    class Meta:
        unknown = RAISE

    refresh_token = fields.String(required=True, validate=validate.Length(min=10, max=2048))


class PostCreateSchema(Schema):
    class Meta:
        unknown = RAISE

    content = fields.String(required=True, validate=validate.Length(min=1, max=1000))
    visibility = fields.String(load_default="public", validate=validate.OneOf(VISIBILITY_CHOICES))


class PostUpdateSchema(Schema):
    class Meta:
        unknown = RAISE

    content = fields.String(validate=validate.Length(min=1, max=1000))
    visibility = fields.String(validate=validate.OneOf(VISIBILITY_CHOICES))


login_schema = LoginSchema()
refresh_schema = RefreshSchema()
post_create_schema = PostCreateSchema()
post_update_schema = PostUpdateSchema()


def problem(status: int, title: str, detail: str, code: str, extra_headers: dict | None = None) -> Response:
    """Trả lỗi chuẩn RFC 9457 application/problem+json theo OpenAPI Buổi 6."""
    payload = {
        "type": f"https://api.example.com/problems/{code.lower()}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.path,
        "code": code,
    }
    resp = jsonify(payload)
    resp.status_code = status
    resp.mimetype = "application/problem+json"
    if extra_headers:
        for k, v in extra_headers.items():
            resp.headers[k] = v
    return resp


def _seed_initial_data() -> None:
    if User.query.count() == 0:
        alice = User(
            id="user-alice",
            username="alice",
            password_hash=generate_password_hash("AliceStrong!2026"),
            is_admin=False,
        )
        bob = User(
            id="user-bob",
            username="bob",
            password_hash=generate_password_hash("BobStrong!2026"),
            is_admin=False,
        )
        db.session.add_all([alice, bob])
        db.session.flush()

        db.session.add_all(
            [
                Post(
                    id="post-public-1",
                    author_id="user-alice",
                    content="Chào mừng đến với Social Network API (Buổi 6 + Bảo mật Buổi 10)!",
                    visibility="public",
                ),
                Post(
                    id="post-private-1",
                    author_id="user-alice",
                    content="Ghi chú riêng tư của Alice — không được lộ cho người khác.",
                    visibility="private",
                ),
            ]
        )
        db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    # --- Lớp 1: Secrets từ biến môi trường, không hardcode ---
    jwt_secret = (test_config or {}).get("JWT_SECRET") or os.environ["JWT_SECRET"]
    refresh_secret = (test_config or {}).get("REFRESH_SECRET") or os.environ["REFRESH_SECRET"]
    database_url = (test_config or {}).get("DATABASE_URL") or os.environ["DATABASE_URL"]
    storage_uri = (test_config or {}).get("RATELIMIT_STORAGE_URI") or os.environ.get(
        "RATELIMIT_STORAGE_URI", "memory://"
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
        MAX_CONTENT_LENGTH=64 * 1024,  # 64KB
        JWT_SECRET=jwt_secret,
        REFRESH_SECRET=refresh_secret,
        ACCESS_TTL_SECONDS=int(os.environ.get("ACCESS_TTL_SECONDS", "900")),
        REFRESH_TTL_SECONDS=int(os.environ.get("REFRESH_TTL_SECONDS", "86400")),
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    with app.app_context():
        db.create_all()
        _seed_initial_data()

    # --- Lớp 2: Security Headers & HTTPS qua Flask-Talisman ---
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
    def harden_headers(resp):
        if request.path.startswith("/auth/") or request.path.startswith("/posts"):
            resp.cache_control.no_store = True
        return resp

    # --- Lớp 3: Rate Limiting qua Flask-Limiter ---
    def decode_access_token(token: str) -> dict:
        return jwt.decode(
            token,
            app.config["JWT_SECRET"],
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "scope", "type"]},
        )

    def client_key() -> str:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            try:
                claims = decode_access_token(auth[7:])
                if claims.get("type") == "access":
                    return f"u:{claims['sub']}"
            except jwt.PyJWTError:
                pass
        return f"ip:{get_remote_address()}"

    limiter = Limiter(
        client_key,
        app=app,
        storage_uri=storage_uri,
        default_limits=["200/hour", "60/minute"],
        headers_enabled=True,
    )

    def _issue_token_pair(user: User) -> dict:
        now = datetime.now(timezone.utc)
        access_ttl = app.config["ACCESS_TTL_SECONDS"]
        refresh_ttl = app.config["REFRESH_TTL_SECONDS"]
        refresh_jti = str(uuid.uuid4())

        access_token = jwt.encode(
            {
                "sub": user.id,
                "type": "access",
                "scope": "posts:read posts:write",
                "iat": now,
                "exp": now + timedelta(seconds=access_ttl),
            },
            app.config["JWT_SECRET"],
            algorithm="HS256",
        )
        refresh_exp = now + timedelta(seconds=refresh_ttl)
        refresh_token = jwt.encode(
            {
                "sub": user.id,
                "type": "refresh",
                "jti": refresh_jti,
                "iat": now,
                "exp": refresh_exp,
            },
            app.config["REFRESH_SECRET"],
            algorithm="HS256",
        )
        db.session.add(RefreshTokenRecord(jti=refresh_jti, user_id=user.id, revoked=False, expires_at=refresh_exp))
        db.session.commit()
        return {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": access_ttl,
            "refresh_token": refresh_token,
        }

    def _try_authenticate_optional() -> dict | None:
        auth = request.headers.get("Authorization", "")
        if not auth:
            return None
        if not auth.startswith("Bearer "):
            return False  # Token header sai định dạng
        try:
            claims = decode_access_token(auth[7:])
            if claims.get("type") != "access":
                return False
            return claims
        except jwt.PyJWTError:
            return False

    def jwt_required(required_scope: str = "posts:write"):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                auth = request.headers.get("Authorization", "")
                if not auth.startswith("Bearer "):
                    return problem(
                        401,
                        "Unauthorized",
                        "Missing Bearer access token.",
                        "MISSING_TOKEN",
                        {"WWW-Authenticate": 'Bearer realm="social-api"'},
                    )
                try:
                    claims = decode_access_token(auth[7:])
                    if claims.get("type") != "access":
                        raise jwt.InvalidTokenError("Wrong token type")
                except jwt.PyJWTError:
                    return problem(
                        401,
                        "Unauthorized",
                        "Access token is invalid or expired.",
                        "INVALID_TOKEN",
                        {"WWW-Authenticate": 'Bearer error="invalid_token"'},
                    )
                scopes = set(str(claims.get("scope", "")).split())
                if required_scope and required_scope not in scopes:
                    return problem(403, "Forbidden", f"Missing required scope: {required_scope}", "INSUFFICIENT_SCOPE")
                g.user = claims
                return fn(*args, **kwargs)

            return wrapper

        return decorator

    def _require_json_body():
        if not request.is_json:
            return None, problem(
                415,
                "Unsupported Media Type",
                "Content-Type must be application/json.",
                "UNSUPPORTED_MEDIA_TYPE",
            )
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return None, problem(400, "Bad Request", "Malformed JSON object.", "BAD_REQUEST")
        return body, None

    @app.errorhandler(ValidationError)
    def handle_validation(err):
        return problem(422, "Validation Error", str(err.messages), "VALIDATION_ERROR")

    @app.errorhandler(413)
    def handle_too_large(_err):
        return problem(413, "Payload Too Large", "Request body exceeds 64KB limit.", "PAYLOAD_TOO_LARGE")

    @app.errorhandler(429)
    def handle_too_many(_err):
        return problem(429, "Too Many Requests", "Rate limit exceeded. Please retry later.", "RATE_LIMIT_EXCEEDED")

    @app.errorhandler(500)
    def handle_internal(_err):
        return problem(500, "Internal Server Error", "An unexpected error occurred.", "INTERNAL_ERROR")

    @app.get("/healthz")
    @limiter.exempt
    def healthz():
        return jsonify(status="ok"), 200

    # --- Authentication Endpoints (limit theo IP) ---
    @app.post("/auth/login")
    @limiter.limit("5/minute;20/hour", key_func=get_remote_address)
    def login():
        body, err_resp = _require_json_body()
        if err_resp is not None:
            return err_resp
        creds = login_schema.load(body)
        user = User.query.filter_by(username=creds["username"]).first()
        if user is None or not check_password_hash(user.password_hash, creds["password"]):
            # Thông báo chung chống dò tài khoản (SecurityAudit #4)
            return problem(
                401,
                "Invalid Credentials",
                "Invalid username or password.",
                "INVALID_CREDENTIALS",
                {"WWW-Authenticate": 'Bearer realm="social-api"'},
            )
        return jsonify(_issue_token_pair(user)), 200

    @app.post("/auth/refresh")
    @limiter.limit("10/minute", key_func=get_remote_address)
    def refresh_token():
        body, err_resp = _require_json_body()
        if err_resp is not None:
            return err_resp
        data = refresh_schema.load(body)
        try:
            claims = jwt.decode(
                data["refresh_token"],
                app.config["REFRESH_SECRET"],
                algorithms=["HS256"],
                options={"require": ["sub", "exp", "jti", "type"]},
            )
            if claims.get("type") != "refresh":
                raise jwt.InvalidTokenError("Not a refresh token")
        except jwt.PyJWTError:
            return problem(401, "Invalid Refresh Token", "Refresh token is invalid or expired.", "INVALID_REFRESH")

        rec = db.session.get(RefreshTokenRecord, claims["jti"])
        if rec is None or rec.revoked:
            return problem(401, "Invalid Refresh Token", "Refresh token has been revoked or reused.", "REVOKED_REFRESH")

        # Token rotation: thu hồi refresh token cũ trước khi phát cặp mới (SecurityAudit #3)
        rec.revoked = True
        user = db.session.get(User, rec.user_id)
        if user is None:
            db.session.commit()
            return problem(401, "Invalid Refresh Token", "User no longer exists.", "INVALID_REFRESH")
        return jsonify(_issue_token_pair(user)), 200

    # --- Posts CRUD Endpoints (OpenAPI Buổi 6 + Full CRUD + BOLA + Rate Limit theo user) ---
    @app.get("/posts")
    @limiter.limit("30/minute")
    def list_posts():
        claims = _try_authenticate_optional()
        if claims is False:
            return problem(401, "Unauthorized", "Invalid access token.", "INVALID_TOKEN")
        if claims is None:
            posts = Post.query.filter_by(visibility="public").order_by(Post.created_at.desc()).all()
        else:
            posts = (
                Post.query.filter((Post.visibility == "public") | (Post.author_id == claims["sub"]))
                .order_by(Post.created_at.desc())
                .all()
            )
        return jsonify(posts=[p.to_dict() for p in posts]), 200

    @app.post("/posts")
    @limiter.limit("10/minute")
    @jwt_required("posts:write")
    def create_post():
        body, err_resp = _require_json_body()
        if err_resp is not None:
            return err_resp
        payload = post_create_schema.load(body)
        clean_content = payload["content"].strip()
        if not clean_content:
            return problem(422, "Validation Error", "content cannot be blank.", "VALIDATION_ERROR")
        post = Post(
            author_id=g.user["sub"],
            content=clean_content,
            visibility=payload["visibility"],
        )
        db.session.add(post)
        db.session.commit()
        return jsonify(post.to_dict()), 201

    @app.get("/posts/<string:post_id>")
    @limiter.limit("30/minute")
    def get_post_by_id(post_id: str):
        if not 1 <= len(post_id) <= 64:
            return problem(400, "Bad Request", "Invalid post id length.", "INVALID_ID")
        claims = _try_authenticate_optional()
        if claims is False:
            return problem(
                401,
                "Unauthorized",
                "Invalid or expired access token.",
                "INVALID_TOKEN",
                {"WWW-Authenticate": 'Bearer error="invalid_token"'},
            )
        post = db.session.get(Post, post_id)
        if post is None:
            return problem(404, "Not Found", "Post does not exist or is not visible.", "POST_NOT_FOUND")
        if post.visibility == "public":
            return jsonify(post.to_dict()), 200
        if claims is None:
            return problem(
                401,
                "Unauthorized",
                "Authentication required to view this post.",
                "AUTH_REQUIRED",
                {"WWW-Authenticate": 'Bearer realm="social-api"'},
            )
        # BOLA check (SecurityAudit #5): private/followers chỉ author mới xem được trong bản demo này
        if post.author_id != claims["sub"]:
            return problem(404, "Not Found", "Post does not exist or is not visible.", "POST_NOT_FOUND")
        return jsonify(post.to_dict()), 200

    @app.patch("/posts/<string:post_id>")
    @limiter.limit("10/minute")
    @jwt_required("posts:write")
    def update_post(post_id: str):
        body, err_resp = _require_json_body()
        if err_resp is not None:
            return err_resp
        if not body:
            return problem(400, "Bad Request", "Update payload cannot be empty.", "EMPTY_BODY")
        updates = post_update_schema.load(body)
        post = db.session.get(Post, post_id)
        if post is None:
            return problem(404, "Not Found", "Post not found.", "POST_NOT_FOUND")
        if post.author_id != g.user["sub"]:
            return problem(403, "Forbidden", "You can only edit your own posts.", "FORBIDDEN")
        if "content" in updates:
            clean = updates["content"].strip()
            if not clean:
                return problem(422, "Validation Error", "content cannot be blank.", "VALIDATION_ERROR")
            post.content = clean
        if "visibility" in updates:
            post.visibility = updates["visibility"]
        db.session.commit()
        return jsonify(post.to_dict()), 200

    @app.delete("/posts/<string:post_id>")
    @limiter.limit("10/minute")
    @jwt_required("posts:write")
    def delete_post(post_id: str):
        post = db.session.get(Post, post_id)
        if post is None:
            return problem(404, "Not Found", "Post not found.", "POST_NOT_FOUND")
        if post.author_id != g.user["sub"]:
            return problem(403, "Forbidden", "You can only delete your own posts.", "FORBIDDEN")
        db.session.delete(post)
        db.session.commit()
        return "", 204

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5062")), debug=False)
