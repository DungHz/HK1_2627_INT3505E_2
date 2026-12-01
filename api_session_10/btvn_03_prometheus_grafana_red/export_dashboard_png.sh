#!/usr/bin/env bash
# Xuất PNG dashboard Grafana 4 panel RED qua grafana-image-renderer
set -euo pipefail

GRAFANA_URL="${1:-http://127.0.0.1:3000}"
OUT_FILE="${2:-dashboard_red.png}"
RENDER_URL="${GRAFANA_URL}/render/d/btvn3-red-4panels/flask-api-red-monitoring-dashboard-4-panels?orgId=1&from=now-15m&to=now&width=1600&height=950&kiosk"

echo "[export] Rendering Grafana dashboard PNG -> ${OUT_FILE}"
curl -fsS -u "admin:admin" "$RENDER_URL" -o "$OUT_FILE"
ls -lh "$OUT_FILE"
