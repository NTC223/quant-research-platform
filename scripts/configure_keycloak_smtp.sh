#!/usr/bin/env bash

set -euo pipefail

KEYCLOAK_ADMIN="${KEYCLOAK_ADMIN:-admin}"
KEYCLOAK_ADMIN_PASSWORD="${KEYCLOAK_ADMIN_PASSWORD:?KEYCLOAK_ADMIN_PASSWORD is required}"
KEYCLOAK_REALM="${KEYCLOAK_REALM:-data-platform}"
COMPOSE_CMD="docker compose --env-file .env -f infra/docker-compose.yml"

: "${SMTP_HOST:?SMTP_HOST chưa set (xem .env)}"
: "${SMTP_PORT:?SMTP_PORT chưa set (xem .env)}"
: "${SMTP_USER:?SMTP_USER chưa set -- điền Gmail của bạn vào .env}"
: "${SMTP_PASSWORD:?SMTP_PASSWORD chưa set -- điền Gmail App Password vào .env}"
SMTP_FROM="${SMTP_FROM:-${SMTP_USER}}"

echo "Đăng nhập admin qua kcadm.sh bên trong container keycloak..."
$COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh config credentials \
    --server http://localhost:8080/auth \
    --realm master \
    --user "${KEYCLOAK_ADMIN}" \
    --password "${KEYCLOAK_ADMIN_PASSWORD}"

echo "Ghi smtpServer vào realm '${KEYCLOAK_REALM}'..."
$COMPOSE_CMD exec -T \
    -e SMTP_HOST="${SMTP_HOST}" \
    -e SMTP_PORT="${SMTP_PORT}" \
    -e SMTP_FROM="${SMTP_FROM}" \
    -e SMTP_USER="${SMTP_USER}" \
    -e SMTP_PASSWORD="${SMTP_PASSWORD}" \
    -e KEYCLOAK_REALM="${KEYCLOAK_REALM}" \
    keycloak sh -c '
        /opt/keycloak/bin/kcadm.sh update "realms/${KEYCLOAK_REALM}" \
            -s "smtpServer.host=${SMTP_HOST}" \
            -s "smtpServer.port=${SMTP_PORT}" \
            -s "smtpServer.from=${SMTP_FROM}" \
            -s "smtpServer.auth=true" \
            -s "smtpServer.starttls=true" \
            -s "smtpServer.user=${SMTP_USER}" \
            -s "smtpServer.password=${SMTP_PASSWORD}"
    '

echo "OK: đã áp smtpServer (host=${SMTP_HOST} user=${SMTP_USER}) vào realm '${KEYCLOAK_REALM}'."
