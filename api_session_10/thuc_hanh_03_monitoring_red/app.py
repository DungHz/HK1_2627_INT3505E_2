"""Phần 3 · Thực hành 6.2: Lộ RED metrics từ Flask bằng prometheus_flask_exporter."""

import os
import time
from flask import Flask, jsonify, request
from prometheus_flask_exporter import PrometheusMetrics
from prometheus_flask_exporter.multiprocess import GunicornPrometheusMetrics

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


def create_app() -> Flask:
    app = Flask(__name__)

    # Hỗ trợ cả single-process (dev/test) và multi-worker Gunicorn (khi set PROMETHEUS_MULTIPROC_DIR)
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        metrics = GunicornPrometheusMetrics(
            app,
            group_by="endpoint",
            buckets=LATENCY_BUCKETS,
        )
    else:
        metrics = PrometheusMetrics(
            app,
            group_by="endpoint",
            buckets=LATENCY_BUCKETS,
        )

    metrics.info("flask_api_info", "Flask RED Metrics Demo", version=os.environ.get("APP_VERSION", "1.0.0"))

    order_seq = {"value": 41}

    @app.route("/orders", methods=["POST"])
    def create_order():
        """Endpoint mẫu từ Slide 18, hỗ trợ tham số delay/fail để kiểm thử p95 và 5xx."""
        body = request.get_json(silent=True) or {}
        delay = float(body.get("delay_seconds", 0))
        if 0 < delay <= 3.0:
            time.sleep(delay)
        if body.get("simulate_error"):
            return jsonify({"error": "upstream failure"}), 500
        order_seq["value"] += 1
        return jsonify({"id": order_seq["value"]}), 201

    @app.route("/health")
    @metrics.do_not_track()
    def health():
        return "ok", 200

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
