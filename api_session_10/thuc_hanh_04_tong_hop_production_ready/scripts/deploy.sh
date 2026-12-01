#!/usr/bin/env bash
# Rollout immutable image digest/SHA với readiness check và auto-rollback
set -euo pipefail

IMAGE_REF="${1:?Usage: $0 <image_digest_or_sha_ref> <git_sha>}"
GIT_SHA="${2:?Usage: $0 <image_digest_or_sha_ref> <git_sha>}"
STATE_FILE="/opt/orders-api/current_release"
PREV_REF=""

if [[ -f "$STATE_FILE" ]]; then
  PREV_REF="$(cat "$STATE_FILE")"
fi

echo "[deploy] Pulling ${IMAGE_REF}"
docker pull "$IMAGE_REF"

export APP_IMAGE="$IMAGE_REF"
export APP_VERSION="$GIT_SHA"
docker compose up -d --no-deps api

for i in $(seq 1 20); do
  if docker compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2)"; then
    echo "$IMAGE_REF" > "$STATE_FILE"
    echo "[deploy] Readiness PASSED for ${GIT_SHA}"
    exit 0
  fi
  sleep 1
done

echo "[deploy] Readiness FAILED for ${GIT_SHA}! Initiating rollback..." >&2
if [[ -n "$PREV_REF" ]]; then
  export APP_IMAGE="$PREV_REF"
  docker compose up -d --no-deps api
  echo "[deploy] Rolled back to ${PREV_REF}" >&2
fi
exit 1
