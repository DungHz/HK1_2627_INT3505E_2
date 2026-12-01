#!/usr/bin/env bash
# /opt/api/deploy.sh — Deploy immutable image theo Git SHA với readiness check & auto-rollback
# Cách dùng trên VM Ubuntu: /opt/api/deploy.sh <git_sha>
set -euo pipefail

SHA="${1:?Usage: $0 <git_sha>}"
IMAGE_REPO="${IMAGE_REPO:-ghcr.io/your-org/your-repo}"
APP_NAME="${APP_NAME:-flask-api}"
PORT="${PORT:-8000}"
STATE_DIR="${STATE_DIR:-/opt/api}"
CURRENT_FILE="${STATE_DIR}/current_sha"
NEW_IMG="${IMAGE_REPO}:${SHA}"

PREV_SHA=""
if [[ -f "$CURRENT_FILE" ]]; then
  PREV_SHA="$(cat "$CURRENT_FILE")"
fi

echo "[deploy] Pulling immutable image: ${NEW_IMG}"
# VM cần đăng nhập GHCR trước (docker login ghcr.io bằng PAT read:packages)
if [[ -n "${GHCR_USER:-}" && -n "${GHCR_TOKEN:-}" ]]; then
  echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
fi
docker pull "$NEW_IMG"

start_container() {
  local img="$1"
  local sha="$2"
  docker rm -f "$APP_NAME" >/dev/null 2>&1 || true
  docker run -d \
    --name "$APP_NAME" \
    --restart unless-stopped \
    -p "${PORT}:8000" \
    -e "APP_VERSION=${sha}" \
    -e "APP_ENV=production" \
    "$img" >/dev/null
}

wait_for_readiness() {
  local retries=15
  for i in $(seq 1 "$retries"); do
    if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1 && \
       curl -fsS "http://127.0.0.1:${PORT}/readyz" >/dev/null 2>&1; then
      echo "[deploy] Health & readiness checks PASSED (attempt ${i}/${retries})"
      return 0
    fi
    sleep 1
  done
  return 1
}

echo "[deploy] Starting new container ${APP_NAME} with ${NEW_IMG}"
start_container "$NEW_IMG" "$SHA"

if wait_for_readiness; then
  mkdir -p "$STATE_DIR"
  echo "$SHA" > "$CURRENT_FILE"
  echo "[deploy] Smoke test /api/info:"
  curl -fsS "http://127.0.0.1:${PORT}/api/info"
  echo ""
  echo "[deploy] SUCCESS: deployed SHA ${SHA}"
  exit 0
fi

echo "[deploy] ERROR: Readiness check FAILED for ${NEW_IMG}. Container logs:" >&2
docker logs --tail 50 "$APP_NAME" >&2 || true

if [[ -n "$PREV_SHA" && "$PREV_SHA" != "$SHA" ]]; then
  PREV_IMG="${IMAGE_REPO}:${PREV_SHA}"
  echo "[deploy] Rolling back to previous immutable image: ${PREV_IMG}" >&2
  start_container "$PREV_IMG" "$PREV_SHA"
  if wait_for_readiness; then
    echo "[deploy] ROLLBACK SUCCEEDED: restored ${PREV_SHA}" >&2
  else
    echo "[deploy] CRITICAL: Rollback to ${PREV_SHA} also failed!" >&2
  fi
else
  echo "[deploy] No previous SHA available for rollback. Stopping broken container." >&2
  docker rm -f "$APP_NAME" >/dev/null 2>&1 || true
fi

exit 1
