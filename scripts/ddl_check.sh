#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${SCRIPT_DIR}/.." && pwd)"
C="${POSTGRES_CONTAINER:-postgres}"
DB="${1:-${DDL_CHECK_DB:-ddl_check}}"
if [[ ! "$DB" =~ ^[a-z_][a-z0-9_]*$ ]]; then
    echo "ddl_check.sh: tên database không hợp lệ: '$DB' (chỉ a-z, 0-9, _)" >&2
    exit 2
fi
SRC_TMP="/tmp/ddl_src_${DB}"

docker exec "$C" rm -rf "$SRC_TMP"
trap 'docker exec "$C" rm -rf "$SRC_TMP" 2>/dev/null || true' EXIT

docker cp "$REPO/infra/postgres/init" "$C:$SRC_TMP"

docker exec -i "$C" psql -v ON_ERROR_STOP=1 -U alpha -d postgres \
    -c "DROP DATABASE IF EXISTS ${DB};" -c "CREATE DATABASE ${DB};"

docker exec -i "$C" psql -v ON_ERROR_STOP=1 -U alpha -d "${DB}" \
    -f "$SRC_TMP/research/00_init_all.sql"

echo "DDL OK -> database ${DB}"
