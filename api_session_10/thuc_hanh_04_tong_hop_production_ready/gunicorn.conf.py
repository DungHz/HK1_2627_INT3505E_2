"""Gunicorn configuration tuned for ~2,000 users/day + burst headroom."""

import os

bind = "0.0.0.0:8000"
# Giá trị mặc định cho 2 vCPU VM; điều chỉnh sau khi chạy load test thực tế
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"
timeout = 30
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 100
accesslog = "-"
errorlog = "-"
