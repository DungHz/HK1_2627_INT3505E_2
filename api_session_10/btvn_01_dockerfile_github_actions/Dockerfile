# Stage 1: Builder — cài toàn bộ dependencies vào /opt/venv
FROM python:3.12-slim AS builder
WORKDIR /app
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Stage 2: Runtime — image nhẹ, non-root, gắn nhãn phiên bản bằng Git SHA
FROM python:3.12-slim
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="flask-tasks-api" \
      org.opencontainers.image.revision="${APP_VERSION}"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION}

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY app.py .

USER 65532:65532
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"

CMD ["gunicorn", "-b", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "app:app"]
