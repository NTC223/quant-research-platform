#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
BACKUP_DIR="${PROJECT_ROOT}/infra/postgres/backups"

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGDATABASE="${PGDATABASE:-alpha_app}"
PGUSER="${PGUSER:-alpha}"
SCHEMAS=("research" "pool" "auth" "community")

mkdir -p "${BACKUP_DIR}"

run_psql() {
    PGPASSWORD="${PGPASSWORD}" psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" "$@"
}

do_backup() {
    local FILENAME="${1:-backup_$(date +%Y%m%d_%H%M%S).sql}"
    local BACKUP_PATH="${BACKUP_DIR}/${FILENAME}"

    if [[ ! "${FILENAME}" =~ \.sql$ ]]; then
        BACKUP_PATH="${BACKUP_PATH}.sql"
    fi

    echo "==> Backing up schemas '${SCHEMAS[*]}' to ${BACKUP_PATH} ..."

    local SCHEMA_ARGS=()
    for s in "${SCHEMAS[@]}"; do
        SCHEMA_ARGS+=(--schema="${s}")
    done

    PGPASSWORD="${PGPASSWORD}" pg_dump \
        -h "${PGHOST}" \
        -p "${PGPORT}" \
        -U "${PGUSER}" \
        -d "${PGDATABASE}" \
        "${SCHEMA_ARGS[@]}" \
        --no-owner \
        --no-acl \
        --format=plain \
        > "${BACKUP_PATH}"

    echo "==> Backup complete: ${BACKUP_PATH}"
    echo "    Size: $(du -sh "${BACKUP_PATH}" | cut -f1)"
}

do_restore() {
    local BACKUP_FILE="$1"

    if [[ -z "${BACKUP_FILE}" ]]; then
        echo "Error: specify a backup filename."
        echo "Run '$0 list' to see available backups."
        exit 1
    fi

    local BACKUP_PATH="${BACKUP_FILE}"
    if [[ ! -f "${BACKUP_FILE}" ]]; then
        BACKUP_PATH="${BACKUP_DIR}/${BACKUP_FILE}"
        if [[ ! -f "${BACKUP_PATH}" ]]; then
            BACKUP_PATH="${BACKUP_FILE}.sql"
        fi
    fi

    if [[ ! -f "${BACKUP_PATH}" ]]; then
        echo "Error: backup file not found: ${BACKUP_FILE}"
        echo "Run '$0 list' to see available backups."
        exit 1
    fi

    echo "==> Restoring schemas '${SCHEMAS[*]}' from ${BACKUP_PATH} ..."
    echo "    This will DROP and recreate the schemas. Ctrl-C to abort."
    sleep 3

    for s in "${SCHEMAS[@]}"; do
        PGPASSWORD="${PGPASSWORD}" psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
            -c "DROP SCHEMA IF EXISTS ${s} CASCADE;"
    done

    for s in "${SCHEMAS[@]}"; do
        PGPASSWORD="${PGPASSWORD}" psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
            -c "CREATE SCHEMA IF NOT EXISTS ${s};"
    done

    PGPASSWORD="${PGPASSWORD}" psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
        --set="search_path=research,pool,auth,community,public" \
        -f "${BACKUP_PATH}"

    echo "==> Restore complete."
}

do_list() {
    echo "Available backups in ${BACKUP_DIR}:"
    if [[ -d "${BACKUP_DIR}" ]]; then
        ls -lh "${BACKUP_DIR}"/*.sql 2>/dev/null || echo "(none)"
    else
        echo "(directory does not exist)"
    fi
}

COMMAND="${1:-}"

case "${COMMAND}" in
    backup)
        do_backup "${2:-}"
        ;;
    restore)
        do_restore "${2:-}"
        ;;
    list)
        do_list
        ;;
    *)
        echo "Usage: $0 {backup|restore|list} [filename]"
        echo ""
        echo "Commands:"
        echo "  backup [filename]   Dump the schemas (${SCHEMAS[*]}) to ${BACKUP_DIR}/"
        echo "  restore <filename>  Restore the schemas from a backup file"
        echo "  list                List available backups"
        exit 1
        ;;
esac
