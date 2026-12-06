#!/usr/bin/env bash
set -euo pipefail

DRY_RUN="${1:-}"
[[ "${DRY_RUN}" == "--dry-run" ]] && DRY_RUN="true" || DRY_RUN="false"

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGDATABASE="${PGDATABASE:-alpha_app}"
PGUSER="${PGUSER:-alpha}"
SCHEMA="${SCHEMA:-research}"

RETAIN_MONTHS_HEALTH="${RETAIN_MONTHS_HEALTH:-1}"
RETAIN_MONTHS_METRICS="${RETAIN_MONTHS_METRICS:-3}"
RETAIN_MONTHS_TRACKING="${RETAIN_MONTHS_TRACKING:-3}"
RETAIN_MONTHS_POSITIONS="${RETAIN_MONTHS_POSITIONS:-3}"
RETAIN_MONTHS_ARTIFACTS="${RETAIN_MONTHS_ARTIFACTS:-6}"

ICEBERG_EXPORT="${ICEBERG_EXPORT:-false}"

ARCHIVAL_JOB="${ARCHIVAL_JOB:-/opt/alpha-platform/apps/api/app/workers/archival_partition_job.py}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

REPORT_FILE="/tmp/partition_report_$$.txt"
echo "" > "${REPORT_FILE}"

run_sql() {
    PGPASSWORD="${PGPASSWORD}" psql \
        -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
        --set="schema=${SCHEMA}" -v ON_ERROR_STOP=1 -t "$@"
}

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }
warn() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] WARN: $*" >&2; }

declare -A PARTITIONED_TABLES=(
    ["alpha_ranking"]="${RETAIN_MONTHS_TRACKING}"
    ["alpha_tracking"]="${RETAIN_MONTHS_TRACKING}"
)
declare -A TABLE_SCHEMA=(
    ["alpha_ranking"]="pool"
    ["alpha_tracking"]="pool"
)

log "Creating partitions for current and next month..."

for i in 0 1 2; do
    TARGET_MONTH=$(date -d "+${i} month" +"%Y-%m")
    YEAR=$(date -d "+${i} month" +"%Y")
    MONTH=$(date -d "+${i} month" +"%m")
    NEXT_YEAR=$YEAR
    NEXT_MONTH=$((10#$MONTH + 1))
    if [[ "${NEXT_MONTH}" -gt 12 ]]; then
        NEXT_MONTH=1
        NEXT_YEAR=$((YEAR + 1))
    fi
    FROM_DATE="${YEAR}-${MONTH}-01"
    TO_DATE="$(printf '%04d' ${NEXT_YEAR})-$(printf '%02d' ${NEXT_MONTH})-01"
    PART_SUFFIX="y${YEAR}m$(printf '%02d' ${MONTH})"

    for TABLE in "${!PARTITIONED_TABLES[@]}"; do
        PART_NAME="${TABLE}_${PART_SUFFIX}"
        if [[ "${DRY_RUN}" == "true" ]]; then
            log "[DRY-RUN] Would create: ${TABLE_SCHEMA[$TABLE]:-${SCHEMA}}.${PART_NAME}"
        else
            log "Ensuring partition: ${PART_NAME}"
            PGPASSWORD="${PGPASSWORD}" psql \
                -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
                -c "SET search_path TO ${TABLE_SCHEMA[$TABLE]:-${SCHEMA}}, research;" \
                -c "SELECT research.create_partition_if_not_exists(
                        '${TABLE}',
                        '${PART_NAME}',
                        '${FROM_DATE}',
                        '${TO_DATE}'
                    );" >> "${REPORT_FILE}" 2>&1 \
                || warn "Failed to create partition ${PART_NAME}"
        fi
    done
done

log "Detaching expired partitions..."

for TABLE in "${!PARTITIONED_TABLES[@]}"; do
    RETAIN="${PARTITIONED_TABLES[$TABLE]}"
    FULL_TABLE="${TABLE_SCHEMA[$TABLE]:-${SCHEMA}}.${TABLE}"
    if [[ "${RETAIN}" -le 0 ]]; then
        log "Skipping ${TABLE}: retention = 0 (keep all)"
        continue
    fi

    CUTOFF_DATE=$(date -d "-${RETAIN} months" +"%Y-%m")

    PARTITIONS=$(PGPASSWORD="${PGPASSWORD}" psql \
        -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
        -t -c "
        SELECT inhrelid::regclass::text
        FROM pg_inherits
        WHERE inhparent = '${FULL_TABLE}'::regclass
        " 2>/dev/null | grep -E "_y[0-9]{4}m[0-9]{2}" || true)

    for PART in ${PARTITIONS}; do
        PART_DATE=$(echo "${PART}" | grep -oE "_y[0-9]{4}m[0-9]{2}" | head -1)
        CUTOFF_DATE_SUFFIX="y${CUTOFF_DATE//-/m}"

        if [[ -n "${PART_DATE}" && "${PART_DATE}" < "_${CUTOFF_DATE_SUFFIX}" ]]; then
            if [[ "${DRY_RUN}" == "true" ]]; then
                log "[DRY-RUN] Would detach: ${PART} (retention ${RETAIN} months, cutoff ${CUTOFF_DATE})"
            else
                log "Detaching: ${PART} (retention ${RETAIN} months)"
                PGPASSWORD="${PGPASSWORD}" psql \
                    -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" \
                    -c "ALTER TABLE ${FULL_TABLE} DETACH PARTITION ${PART};" \
                    >> "${REPORT_FILE}" 2>&1 \
                    && log "  ↳ Detached OK, schedule for archival" \
                    || warn "Failed to detach ${PART}"

                if [[ "${ICEBERG_EXPORT}" == "true" && -f "${ARCHIVAL_JOB}" ]]; then
                    log "  ↳ Running Iceberg archival for ${PART}..."
                    ${PYTHON_BIN} "${ARCHIVAL_JOB}" \
                        --partition "${PART}" \
                        --parent "${TABLE}" \
                        >> "${REPORT_FILE}" 2>&1 \
                        || warn "Iceberg archival failed for ${PART}"
                fi
            fi
        fi
    done
done

if [[ "${DRY_RUN}" == "true" ]]; then
    log "Dry-run complete. Review ${REPORT_FILE} for actions."
    cat "${REPORT_FILE}"
else
    log "Partition maintenance complete. Log: ${REPORT_FILE}"
    log "Summary:"
    grep -E "NOTICE|CREATE|ERROR|WARN|Detached|Detaching" "${REPORT_FILE}" | head -30 || true
fi

rm -f "${REPORT_FILE}"