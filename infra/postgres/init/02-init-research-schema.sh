#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESEARCH_DIR="${SCRIPT_DIR}/research"

if [[ -f "${RESEARCH_DIR}/00_init_all.sql" ]]; then
    echo "==> [research] Initializing research schema from ${RESEARCH_DIR}..."
    cd "${RESEARCH_DIR}"
    psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" \
        -f "${RESEARCH_DIR}/00_init_all.sql"
    echo "==> [research] Done."
else
    echo "==> [research] 00_init_all.sql not found at ${RESEARCH_DIR}; creating empty schema as fallback..."
    psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" \
        -c "CREATE SCHEMA IF NOT EXISTS research;"
    echo "==> [research] Done (empty schema)."
fi
