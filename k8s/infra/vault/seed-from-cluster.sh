#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KUBECTL="${KUBECTL:-kubectl}"
VAULT_INIT_FILE="${VAULT_INIT_FILE:-}"

if [ $# -lt 2 ]; then
  echo "Cách dùng: $0 <NS> <NAME> [VAULT_PATH]" >&2
  exit 2
fi

NS="$1"
NAME="$2"
VAULT_PATH="${3:-$NS/$NAME}"

secret_json=$("$KUBECTL" get secret "$NAME" -n "$NS" -o json)

decoded_json=$(printf '%s' "$secret_json" | python3 -c '
import sys, json, base64

try:
    doc = json.load(sys.stdin)
except Exception as e:
    sys.stderr.write(f"Lỗi: Không parse được JSON secret: {e}\n")
    sys.exit(1)

data = doc.get("data") or {}
res = {}
for k, v in data.items():
    if v is None:
        continue
    try:
        res[k] = base64.b64decode(v).decode("utf-8")
    except UnicodeDecodeError:
        res[k] = base64.b64decode(v).decode("latin-1")

print(json.dumps(res))
')

printf '%s' "$decoded_json" | VAULT_INIT_FILE="$VAULT_INIT_FILE" KUBECTL="$KUBECTL" "$SCRIPT_DIR/kv-put.sh" "$VAULT_PATH"
