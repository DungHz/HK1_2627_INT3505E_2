"""BTVN Bài 3: Flask API gắn prometheus_flask_exporter để Prometheus scrape & Grafana vẽ 4 panel RED."""

import os
import random
import time
from flask import Flask, jsonify, request
from prometheus_flask_exporter import PrometheusMetrics

LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 2.5, 5.0)


def create_app() -> Flask:
    app = Flask(__name__)
    metrics = PrometheusMetrics(
        app,
        group_by="endpoint",
        buckets=LATENCY_BUCKETS,
    )
    metrics.info(
        "btvn3_flask_api_info",
        "Flask RED Observability Homework API",
        version=os.environ.get("APP_VERSION", "1.0.0"),
    )

    products = [
        {"id": 1, "name": "Mechanical Keyboard", "price": 120},
        {"id": 2, "name": "USB-C Monitor", "price": 320},
        {"id": 3, "name": "Ergonomic Mouse", "price": 75},
    ]
    orders: dict[int, dict] = {}
    seq = {"id": 100}

    @app.get("/health")
    @metrics.do_not_track()
    def health():
        return jsonify(status="ok"), 200

    @app.get("/api/products")
    def list_products():
        # Giả lập độ trễ tự nhiên nhẹ 10-60ms
        if request.args.get("jitter") == "1":
            time.sleep(random.uniform(0.01, 0.06))
        return jsonify(products=products), 200

    @app.post("/api/orders")
    def create_order():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body.get("product_id"):
            return jsonify(error="product_id is required"), 400
        delay = float(body.get("delay_seconds", 0))
        if 0 < delay <= 3.0:
            time.sleep(delay)
        if body.get("fail"):
            return jsonify(error="downstream payment timeout"), 500
        seq["id"] += 1
        order = {"id": seq["id"], "product_id": body["product_id"], "qty": int(body.get("qty", 1))}
        orders[seq["id"]] = order
        return jsonify(order), 201

    @app.get("/api/orders/<int:order_id>")
    def get_order(order_id: int):
        order = orders.get(order_id)
        if order is None:
            return jsonify(error="order not found"), 404
        return jsonify(order), 200

    @app.get("/api/slow")
    def slow_endpoint():
        """Endpoint mô phỏng độ trễ cao để kích hoạt alert ApiP95LatencyHigh."""
        delay = min(max(float(request.args.get("seconds", "0.8")), 0.0), 3.0)
        time.sleep(delay)
        return jsonify(status="slow_ok", slept_seconds=delay), 200

    @app.get("/api/error")
    def error_endpoint():
        """Endpoint mô phỏng lỗi 500 để kiểm thử panel Error Rate."""
        return jsonify(error="simulated internal server error"), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
