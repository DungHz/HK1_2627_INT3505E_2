"""Gunicorn config cho multi-worker Prometheus multiprocess mode."""

import os
from prometheus_flask_exporter.multiprocess import GunicornPrometheusMetrics

bind = "0.0.0.0:8000"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))


def when_ready(server):
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        GunicornPrometheusMetrics.start_http_server_when_ready(
            int(os.environ.get("METRICS_PORT", "9200"))
        )


def child_exit(server, worker):
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        GunicornPrometheusMetrics.mark_process_dead_on_child_exit(worker.pid)
