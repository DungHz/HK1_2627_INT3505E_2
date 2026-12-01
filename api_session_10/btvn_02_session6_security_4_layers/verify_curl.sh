#!/usr/bin/env bash
# Kịch bản curl (Linux / macOS / WSL) chứng minh 4 lớp bảo vệ trên Social Network API
set -euo pipefail

BASE="${BASE:-http://127.0.0.1:5062}"

echo "=== [1] Talisman HTTP -> HTTPS 302 ==="
curl -i -sS "$BASE/posts/post-public-1"

echo -e "\n=== [2] Talisman Security Headers tren HTTPS ==="
curl -i -sS "$BASE/posts/post-public-1" -H "X-Forwarded-Proto: https"

echo -e "\n=== [3] Login Alice ==="
ALICE_TOKEN=$(curl -sS -X POST "$BASE/auth/login" \
  -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" \
  -d '{"username":"alice","password":"AliceStrong!2026"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

echo -e "\n=== [4] JWT Missing -> 401 ==="
curl -i -sS -X POST "$BASE/posts" -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" -d '{"content":"test"}'

echo -e "\n=== [5] Input Validation (Mass Assignment author_id) -> 422 ==="
curl -i -sS -X POST "$BASE/posts" \
  -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $ALICE_TOKEN" \
  -H "Content-Type: application/json" -d '{"content":"test","author_id":"user-bob"}'

echo -e "\n=== [6] Valid Create -> 201 ==="
curl -i -sS -X POST "$BASE/posts" \
  -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $ALICE_TOKEN" \
  -H "Content-Type: application/json" -d '{"content":"Hello secure world","visibility":"public"}'

echo -e "\n=== [7] Rate Limit 10/minute -> 429 ==="
for i in $(seq 1 10); do
  CODE=$(curl -sS -o /dev/null -w "%{http_code}" -X POST "$BASE/posts" \
    -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $ALICE_TOKEN" \
    -H "Content-Type: application/json" -d "{\"content\":\"burst-$i\"}")
  echo "Request #$i -> HTTP $CODE"
done
