#!/usr/bin/env bash
set -euo pipefail

KUBECTL="${KUBECTL:-kubectl}"
NS_VAULT="${NS_VAULT:-vault}"
VAULT_INIT_FILE="${VAULT_INIT_FILE:-}"

if [ -z "$VAULT_INIT_FILE" ] || [ ! -f "$VAULT_INIT_FILE" ]; then
  echo "Lỗi: VAULT_INIT_FILE không tồn tại hoặc không thể đọc được: '$VAULT_INIT_FILE'" >&2
  exit 2
fi

token=$(python3 -c '
import sys, json
try:
    with open(sys.argv[1], "r") as f:
        data = json.load(f)
    tok = data.get("root_token")
    if not tok:
        sys.exit(1)
    print(tok)
except Exception:
    sys.exit(1)
' "$VAULT_INIT_FILE" 2>/dev/null) || {
  echo "Lỗi: Không thể trích xuất root_token từ $VAULT_INIT_FILE" >&2
  exit 2
}

if [ $# -lt 1 ]; then
  echo "Cách dùng: $0 <SNIPPET> [ARG...]" >&2
  exit 2
fi

SNIPPET="$1"
shift

set +e
{ printf '%s\n' "$token"; cat; } | "$KUBECTL" exec -i -n "$NS_VAULT" vault-0 -c vault -- sh -c 'read -r VAULT_TOKEN; export VAULT_TOKEN; '"$SNIPPET" vault-exec "$@"
rc=$?
exit $rc
