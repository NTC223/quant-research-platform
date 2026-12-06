#!/usr/bin/env bash
set -euo pipefail

CONFIRM=0
case "${1:-}" in
  "") ;;
  --confirm) CONFIRM=1 ;;
  *) echo "cách dùng: $0 [--confirm]" >&2; exit 2 ;;
esac
SQL_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/cleanup_alphas.sql"

if [[ $CONFIRM -ne 1 ]]; then
  kubectl -n platform exec -i postgres-0 -c postgres -- sh -c \
    'psql -v ON_ERROR_STOP=1 -v confirm=0 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f -' < "$SQL_FILE"
  echo "chạy khô: không xoá gì (namespace, netpol, user Keycloak, auth.users giữ nguyên). Thêm --confirm để xoá."
  exit 0
fi

kubectl delete ns loadtest --ignore-not-found --wait=true
kubectl -n platform delete networkpolicy loadtest-to-api --ignore-not-found
kubectl -n auth delete networkpolicy loadtest-to-keycloak --ignore-not-found

kubectl -n platform exec -i postgres-0 -c postgres -- sh -c \
  'psql -v ON_ERROR_STOP=1 -v confirm=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f -' < "$SQL_FILE"

ADMIN_PW=$(kubectl -n auth get secret alpha-auth-keycloak -o jsonpath='{.data.admin-password}' | base64 -d)
INNER='
set -euo pipefail
read -r ADMIN_PW
K=/opt/bitnami/keycloak/bin/kcadm.sh
C=/tmp/kcadm-loadtest.config
trap "rm -f $C" EXIT
export KC_CLI_PASSWORD="$ADMIN_PW"
$K config credentials --config $C --server http://localhost:8080 --realm master --user user >/dev/null
unset KC_CLI_PASSWORD
n=0
rows=$($K get users --config $C -r data-platform -q username=loadtest- --limit 1000 --fields id,username --format csv --noquotes)
for row in $rows; do
  id=${row%%,*}; u=${row#*,}
  if [[ "$u" =~ ^loadtest-[0-9]{3}$ ]]; then $K delete users/$id --config $C -r data-platform; n=$((n+1)); fi
done
echo "keycloak: xoá $n user"
'
printf '%s\n' "$ADMIN_PW" | kubectl -n auth exec -i alpha-auth-keycloak-0 -- bash -c "$INNER"

kubectl -n platform exec postgres-0 -c postgres -- sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "delete from auth.users where username ~ \$\$^loadtest-[0-9]{3}\$\$ and email like \$\$%@loadtest.local\$\$"'
echo "cleanup xong"
