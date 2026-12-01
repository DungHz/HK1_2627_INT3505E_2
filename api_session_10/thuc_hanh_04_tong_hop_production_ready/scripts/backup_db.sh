#!/usr/bin/env bash
# Backup PostgreSQL định kỳ (chạy qua cron hoặc trước mỗi lần promote production)
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/opt/orders-api/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
POSTGRES_USER="${POSTGRES_USER:-orders_user}"
POSTGRES_DB="${POSTGRES_DB:-orders_db}"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/orders_db_${TS}.sql.gz"

mkdir -p "$BACKUP_DIR"
echo "[backup] Dumping database ${POSTGRES_DB} -> ${OUT_FILE}"
docker compose exec -T postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" | gzip -9 > "$OUT_FILE"

# Xác minh file backup không rỗng
if [[ ! -s "$OUT_FILE" ]]; then
  echo "[backup] ERROR: Backup file is empty!" >&2
  exit 1
fi

# Dọn các bản backup cũ hơn RETENTION_DAYS ngày
find "$BACKUP_DIR" -name "orders_db_*.sql.gz" -mtime "+${RETENTION_DAYS}" -delete
echo "[backup] Completed successfully: $(ls -lh "$OUT_FILE")"
