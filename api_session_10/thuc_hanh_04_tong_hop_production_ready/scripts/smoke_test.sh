#!/usr/bin/env bash
# Smoke test sau khi deploy (Staging / Production)
set -euo pipefail

BASE_URL="${1:?Usage: $0 https://api.example.com}"

echo "[smoke] 1. Checking /livez"
curl -fsS "${BASE_URL}/livez" | grep -q '"status":"alive"'

echo "[smoke] 2. Checking /readyz"
curl -fsS "${BASE_URL}/readyz" | grep -q '"status":"ready"'

echo "[smoke] 3. Ensuring /metrics is blocked on public edge (expect 403)"
METRICS_CODE="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/metrics")"
if [[ "$METRICS_CODE" != "403" ]]; then
  echo "[smoke] ERROR: /metrics returned ${METRICS_CODE} instead of 403!" >&2
  exit 1
fi

echo "[smoke] 4. Ensuring protected /api/orders rejects unauthenticated requests (expect 401)"
UNAUTH_CODE="$(curl -s -o /dev/null -w '%{http_code}' -X POST "${BASE_URL}/api/orders" -H 'Content-Type: application/json' -d '{"item_name":"probe","quantity":1,"unit_price_cents":1000}')"
if [[ "$UNAUTH_CODE" != "401" ]]; then
  echo "[smoke] ERROR: /api/orders returned ${UNAUTH_CODE} instead of 401!" >&2
  exit 1
fi

echo "[smoke] ALL CHECKS PASSED!"
