#!/usr/bin/env bash

set -euo pipefail

KC_CONTAINER="${KC_CONTAINER:-keycloak}"
KC_INTERNAL_URL="${KC_INTERNAL_URL:-http://localhost:8080/auth}"
KC_REALM="${KC_REALM:-data-platform}"
KC_MASTER_USER="${KC_MASTER_USER:-admin}"
KC_MASTER_PASS="${KC_MASTER_PASS:-admin}"
KC_ADMIN_CLIENT="${KC_ADMIN_CLIENT:-admin-cli}"

USERNAME="${USERNAME:-alice}"
PASSWORD="${PASSWORD:-Alice@123}"
EMAIL="${EMAIL:-${USERNAME}@example.com}"
FIRST_NAME="${FIRST_NAME:-$(echo "${USERNAME}" | sed 's/.*/\u&/')}"
LAST_NAME="${LAST_NAME:-Tester}"
ROLES="${ROLES:-admin researcher}"   # space-separated; realm roles đã khai trong realm-data-platform.json

log()  { printf '\033[1;34m[seed]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
fail() { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }

run_kc() {
  docker exec -e LANG=C.UTF-8 -e LC_ALL=C.UTF-8 "${KC_CONTAINER}" "$@" \
    | tr -d '\0' \
    | sed '1s/^\xef\xbb\xbf//'
}

require_container() {
  if ! docker ps --format '{{.Names}}' | grep -qx "${KC_CONTAINER}"; then
    fail "Container '${KC_CONTAINER}' chưa chạy. Start bằng:
  docker compose --env-file .env -f infra/docker-compose.yml up -d keycloak"
  fi
}

require_container

log "Auth admin client vào realm master"
run_kc /opt/keycloak/bin/kcadm.sh config credentials \
  --server "${KC_INTERNAL_URL}" \
  --realm master \
  --client "${KC_ADMIN_CLIENT}" \
  --user  "${KC_MASTER_USER}" \
  --password "${KC_MASTER_PASS}" >/dev/null

log "Tra cứu realm '${KC_REALM}'"
REALM_ID="$(run_kc /opt/keycloak/bin/kcadm.sh get "realms/${KC_REALM}" \
  | sed -n 's/^  "id" : "\(.*\)",$/\1/p' | head -n1)"

if [[ -z "${REALM_ID}" ]]; then
  fail "Không tìm thấy realm '${KC_REALM}'. Kiểm tra:
  docker exec ${KC_CONTAINER} /opt/keycloak/bin/kcadm.sh get realms | grep -E 'realm|name'"
fi

log "Tra cứu user '${USERNAME}' trong realm '${KC_REALM}'"
USER_ID="$(run_kc /opt/keycloak/bin/kcadm.sh get "users?username=${USERNAME}&exact=true" -r "${KC_REALM}" \
  | sed -n 's/^[[:space:]]*"id"[ \t]*:[[:space:]]*"\([^"]*\)".*/\1/p' \
  | head -n1)"

if [[ -z "${USER_ID}" ]]; then
  log "Tạo user '${USERNAME}' <${EMAIL}>"
  USER_ID="$(run_kc /opt/keycloak/bin/kcadm.sh create users -r "${KC_REALM}" \
    -s username="${USERNAME}" \
    -s email="${EMAIL}" \
    -s firstName="${FIRST_NAME}" \
    -s lastName="${LAST_NAME}" \
    -s enabled=true \
    -s emailVerified=true \
    2>&1 | sed -n "s/^.*'id' : '\(.*\)'.*$/\1/p")"

  if [[ -z "${USER_ID}" ]]; then
    fail "Tạo user thất bại. Kiểm tra log container keycloak:
  docker logs ${KC_CONTAINER} --tail 50"
  fi
  log "Đã tạo user '${USERNAME}' với id ${USER_ID}"
else
  log "User '${USERNAME}' đã tồn tại (id ${USER_ID}). Set lại email + bật enabled"
  run_kc /opt/keycloak/bin/kcadm.sh update "users/${USER_ID}" -r "${KC_REALM}" \
    -s email="${EMAIL}" \
    -s firstName="${FIRST_NAME}" \
    -s lastName="${LAST_NAME}" \
    -s enabled=true \
    -s emailVerified=true >/dev/null
fi

log "Set password cho '${USERNAME}'"
run_kc /opt/keycloak/bin/kcadm.sh set-password \
  -r "${KC_REALM}" \
  --username "${USERNAME}" \
  --new-password "${PASSWORD}" \
  --temporary=false >/dev/null

for ROLE in ${ROLES}; do
  log "Gán role realm '${ROLE}'"
  run_kc /opt/keycloak/bin/kcadm.sh add-roles \
    -r "${KC_REALM}" \
    --username "${USERNAME}" \
    --rolename "${ROLE}" >/dev/null 2>&1 \
    || warn "Không gán được role '${ROLE}' (có thể role chưa khai trong realm export)."
done

cat <<EOF

\033[1;32m✓ User đã sẵn sàng\033[0m
  Realm     : ${KC_REALM}
  Username  : ${USERNAME}
  Password  : ${PASSWORD}
  Email     : ${EMAIL}
  Roles     : ${ROLES}

Đăng nhập tại:  http://localhost:8080/

EOF
