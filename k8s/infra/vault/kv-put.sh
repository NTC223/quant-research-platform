#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT_EXEC="${SCRIPT_DIR}/vault-exec.sh"

if [ $# -lt 1 ]; then
  echo "Cách dùng: $0 <PATH>" >&2
  exit 2
fi

TARGET_PATH="$1"

input_data=$(cat)

is_valid=$(printf '%s' "$input_data" | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
    if isinstance(data, dict):
        print("valid")
    else:
        sys.exit(1)
except Exception:
    sys.exit(1)
' 2>/dev/null) || {
  echo "Lỗi: Stdin không phải là một JSON object hợp lệ" >&2
  exit 2
}

snippet='umask 077; cat > /tmp/kv.json; vault kv put "secret/$1" @/tmp/kv.json >/dev/null; rc=$?; rm -f /tmp/kv.json; exit $rc'

printf '%s' "$input_data" | "$VAULT_EXEC" "$snippet" "$TARGET_PATH"
