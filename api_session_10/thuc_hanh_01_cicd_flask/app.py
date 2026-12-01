"""Phần 1 · Thực hành 4.1: Flask API với /healthz, /readyz cho CI/CD lên VM Ubuntu."""

import os
from flask import Flask, jsonify

app = Flask(__name__)

APP_VERSION = os.environ.get("APP_VERSION", "dev")
SERVICE_NAME = os.environ.get("SERVICE_NAME", "flask-cicd-demo")


def check_dependencies() -> tuple[bool, dict]:
    """Kiểm tra phụ thuộc thiết yếu cho readiness probe (/readyz).

    Có thể giả lập trạng thái chưa sẵn sàng bằng biến môi trường SIMULATE_NOT_READY=1
    để kiểm thử kịch bản rollback của deploy.sh.
    """
    if os.environ.get("SIMULATE_NOT_READY", "0") == "1":
        return False, {"config": "ok", "dependency": "unavailable"}
    return True, {"config": "ok", "dependency": "ok"}


@app.get("/healthz")
def healthz():
    """Liveness probe: chỉ kiểm tra process Flask còn sống, không kiểm tra DB."""
    return jsonify(status="ok", service=SERVICE_NAME, version=APP_VERSION), 200


@app.get("/readyz")
def readyz():
    """Readiness probe: kiểm tra service sẵn sàng nhận traffic."""
    ready, checks = check_dependencies()
    status_code = 200 if ready else 503
    return (
        jsonify(
            status="ready" if ready else "not_ready",
            service=SERVICE_NAME,
            version=APP_VERSION,
            checks=checks,
        ),
        status_code,
    )


@app.get("/api/info")
def info():
    """Trả thông tin phiên bản image đang chạy (đối chiếu đồng nhất version giữa các node)."""
    return (
        jsonify(
            service=SERVICE_NAME,
            version=APP_VERSION,
            environment=os.environ.get("APP_ENV", "production"),
        ),
        200,
    )


@app.get("/api/items")
def list_items():
    """Endpoint nghiệp vụ mẫu phục vụ smoke-test sau deploy."""
    items = [
        {"id": 1, "name": "Continuous Delivery Handbook"},
        {"id": 2, "name": "Site Reliability Engineering"},
    ]
    return jsonify(items=items, version=APP_VERSION), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
