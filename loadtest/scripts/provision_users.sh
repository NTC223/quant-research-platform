#!/usr/bin/env bash
set -euo pipefail

N=${1:-50}
[[ "$N" =~ ^[0-9]+$ ]] && [ "$N" -ge 1 ] && [ "$N" -le 999 ] || { echo "N phải trong 1..999" >&2; exit 2; }
[ -n "${LOADTEST_PASSWORD:-}" ] || { echo "LOADTEST_PASSWORD rỗng" >&2; exit 2; }

ADMIN_PW=$(kubectl -n auth get secret alpha-auth-keycloak -o jsonpath='{.data.admin-password}' | base64 -d)

INNER='
set -euo pipefail
read -r ADMIN_PW
read -r LT_PW
K=/opt/bitnami/keycloak/bin/kcadm.sh
C=/tmp/kcadm-loadtest.config
trap "rm -f $C" EXIT
export KC_CLI_PASSWORD="$ADMIN_PW"
$K config credentials --config $C --server http://localhost:8080 --realm master --user user >/dev/null
unset KC_CLI_PASSWORD
for i in $(seq 1 '"$N"'); do
  u=$(printf "loadtest-%03d" "$i")
  id=$($K get users --config $C -r data-platform -q username=$u -q exact=true --fields id --format csv --noquotes)
  if [ -z "$id" ]; then
    $K create users --config $C -r data-platform -s username=$u -s enabled=true -s emailVerified=true \
      -s email=$u@loadtest.local -s firstName=Load -s lastName=Test >/dev/null
    id=$($K get users --config $C -r data-platform -q username=$u -q exact=true --fields id --format csv --noquotes)
  fi
  $K update users/$id --config $C -r data-platform -s enabled=true -s emailVerified=true \
    -s firstName=Load -s lastName=Test -s "requiredActions=[]"
  pw=${LT_PW//\\/\\\\}; pw=${pw//\"/\\\"}
  printf "{\"type\":\"password\",\"value\":\"%s\",\"temporary\":false}" "$pw" |
    $K update users/$id/reset-password --config $C -r data-platform -f -
  sleep 1
done
'
printf '%s\n%s\n' "$ADMIN_PW" "$LOADTEST_PASSWORD" |
  kubectl -n auth exec -i alpha-auth-keycloak-0 -- bash -c "$INNER"
echo "$N user sẵn sàng (loadtest-001..$(printf '%03d' "$N"))"
