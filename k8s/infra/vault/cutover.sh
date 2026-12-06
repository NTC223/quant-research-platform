#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

KUBECTL="${KUBECTL:-kubectl}"
VAULT_INIT_FILE="${VAULT_INIT_FILE:-}"
BACKUP_DIR="${BACKUP_DIR:-$K8S_DIR/.secret-backup}"

KEEP_POLICY=false
if [ "${1:-}" = "--keep" ]; then
  KEEP_POLICY=true
  shift
fi

if [ $# -lt 3 ]; then
  echo "Cách dùng: $0 [--keep] <LIST_FILE> -- <APPLY_CMD...>" >&2
  exit 2
fi

LIST_FILE="$1"
shift

if [ "$1" != "--" ]; then
  echo "Lỗi: Thiếu ký hiệu '--' phân tách trước lệnh apply" >&2
  exit 2
fi
shift

APPLY_CMD=("$@")
if [ ${#APPLY_CMD[@]} -eq 0 ]; then
  echo "Lỗi: Lệnh apply không được để trống" >&2
  exit 2
fi

if [ ! -f "$LIST_FILE" ]; then
  echo "Lỗi: Không tìm thấy LIST_FILE: '$LIST_FILE'" >&2
  exit 2
fi

mkdir -p "$BACKUP_DIR"

declare -a ROW_NS=()
declare -a ROW_SECRET=()
declare -a ROW_VAULT_PATH=()
declare -a ROW_SEED=()
declare -a ROW_RESTART=()

while IFS= read -r line || [ -n "$line" ]; do
  line=$(echo "$line" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
  [ -z "$line" ] && continue
  [[ "$line" =~ ^# ]] && continue
  read -r r_ns r_secret r_vpath r_seed r_restart <<< "$line"
  ROW_NS+=("$r_ns")
  ROW_SECRET+=("$r_secret")
  ROW_VAULT_PATH+=("$r_vpath")
  ROW_SEED+=("$r_seed")
  ROW_RESTART+=("$r_restart")
done < "$LIST_FILE"

get_secret_sha() {
  local ns="$1"
  local name="$2"
  "$KUBECTL" get secret "$name" -n "$ns" -o json 2>/dev/null | python3 -c '
import json, sys, hashlib
try:
    d = json.load(sys.stdin).get("data") or {}
    print(hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest())
except Exception:
    sys.exit(1)
' 2>/dev/null || echo ""
}

declare -A SHA_BEFORE_MAP=()
declare -A SEED_PATH_SHA=()

echo ">>> Bước 1: Sao lưu Secret và tính sha256 ban đầu..."
for i in "${!ROW_NS[@]}"; do
  ns="${ROW_NS[$i]}"
  sec="${ROW_SECRET[$i]}"
  vpath="${ROW_VAULT_PATH[$i]}"
  seed="${ROW_SEED[$i]}"
  key="${ns}/${sec}"

  if "$KUBECTL" get secret "$sec" -n "$ns" >/dev/null 2>&1; then
    (
      umask 077
      "$KUBECTL" get secret "$sec" -n "$ns" -o yaml > "$BACKUP_DIR/${ns}-${sec}.yaml"
    )
    sha=$(get_secret_sha "$ns" "$sec")
    SHA_BEFORE_MAP["$key"]="$sha"
    if [ "$seed" = "yes" ]; then
      SEED_PATH_SHA["$vpath"]="$sha"
    fi
  else
    if [ "$seed" = "yes" ]; then
      echo "Lỗi: Secret $sec trong namespace $ns không tồn tại để seed (seed=yes)" >&2
      exit 1
    fi
  fi
done

echo ">>> Bước 2: Seed Secret vào Vault..."
for i in "${!ROW_NS[@]}"; do
  ns="${ROW_NS[$i]}"
  sec="${ROW_SECRET[$i]}"
  vpath="${ROW_VAULT_PATH[$i]}"
  seed="${ROW_SEED[$i]}"

  if [ "$seed" = "yes" ]; then
    echo "    Seed $ns/$sec -> Vault path $vpath"
    VAULT_INIT_FILE="$VAULT_INIT_FILE" KUBECTL="$KUBECTL" \
      "$SCRIPT_DIR/seed-from-cluster.sh" "$ns" "$sec" "$vpath"
  fi
done

if [ "$KEEP_POLICY" = "true" ]; then
  echo ">>> Bước 2b: Gắn annotate helm.sh/resource-policy=keep cho các Secret..."
  for i in "${!ROW_NS[@]}"; do
    ns="${ROW_NS[$i]}"
    sec="${ROW_SECRET[$i]}"
    echo "    Annotate keep: $ns/$sec"
    "$KUBECTL" annotate secret "$sec" -n "$ns" helm.sh/resource-policy=keep --overwrite
  done
fi

echo ">>> Bước 3: Áp dụng ExternalSecret..."
"${APPLY_CMD[@]}"

echo ">>> Bước 4: Chờ ExternalSecret Ready..."
for i in "${!ROW_NS[@]}"; do
  ns="${ROW_NS[$i]}"
  sec="${ROW_SECRET[$i]}"

  if ! "$KUBECTL" wait --for=condition=Ready "externalsecret/$sec" -n "$ns" --timeout=120s; then
    echo "ExternalSecret $sec trong $ns chưa Ready. Thử xoá Secret K8s cũ để ESO nhận quyền sở hữu..."
    "$KUBECTL" delete secret "$sec" -n "$ns" --ignore-not-found
    if ! "$KUBECTL" wait --for=condition=Ready "externalsecret/$sec" -n "$ns" --timeout=120s; then
      echo "Lỗi: ExternalSecret $sec trong $ns không đạt trạng thái Ready sau khi xoá và chờ lại." >&2
      exit 1
    fi
  fi
done

echo ">>> Bước 5: Kiểm tra tính toàn vẹn sha256..."
has_mismatch=0

for i in "${!ROW_NS[@]}"; do
  ns="${ROW_NS[$i]}"
  sec="${ROW_SECRET[$i]}"
  vpath="${ROW_VAULT_PATH[$i]}"
  seed="${ROW_SEED[$i]}"
  key="${ns}/${sec}"

  sha_after=$(get_secret_sha "$ns" "$sec")
  if [ -z "$sha_after" ]; then
    echo "Lỗi: Không đọc được Secret $sec trong namespace $ns sau cut-over" >&2
    has_mismatch=1
    continue
  fi

  if [ "$seed" = "yes" ]; then
    expected_sha="${SHA_BEFORE_MAP[$key]:-}"
  else
    expected_sha="${SEED_PATH_SHA[$vpath]:-}"
    sha_before="${SHA_BEFORE_MAP[$key]:-}"
    if [ -n "$sha_before" ] && [ "$sha_before" != "$expected_sha" ]; then
      echo "WARNING: Secret $sec trong $ns trước cut-over có sha256 khác với nguồn seed ($vpath). Đang đồng bộ theo nguồn chung."
    fi
  fi

  if [ "$sha_after" != "$expected_sha" ]; then
    echo "Lỗi: sha256 mismatch cho $ns/$sec (kỳ vọng $expected_sha, thực tế $sha_after)" >&2
    has_mismatch=1
  else
    echo "    OK: $ns/$sec khớp sha256 ($sha_after)"
  fi
done

if [ "$has_mismatch" -ne 0 ]; then
  echo "Cut-over thất bại do lệch sha256. DỪNG LẠI và KHÔNG thực hiện restart bất kỳ workload nào." >&2
  exit 1
fi

echo ">>> Bước 6: Rollout restart workload phụ thuộc..."
declare -a RESTART_WORKLOADS=()
declare -A SEEN_WORKLOADS=()

for i in "${!ROW_NS[@]}"; do
  ns="${ROW_NS[$i]}"
  restart_spec="${ROW_RESTART[$i]}"

  [ "$restart_spec" = "-" ] && continue
  [ -z "$restart_spec" ] && continue

  IFS=',' read -ra targets <<< "$restart_spec"
  for target in "${targets[@]}"; do
    target=$(echo "$target" | tr -d '[:space:]')
    [ -z "$target" ] || [ "$target" = "-" ] && continue
    pair="${ns}:${target}"
    if [ -z "${SEEN_WORKLOADS[$pair]:-}" ]; then
      SEEN_WORKLOADS["$pair"]=1
      RESTART_WORKLOADS+=("$pair")
    fi
  done
done

for pair in "${RESTART_WORKLOADS[@]}"; do
  ns="${pair%%:*}"
  target="${pair#*:}"
  echo "    Rollout restart $target trong namespace $ns..."
  "$KUBECTL" rollout restart "$target" -n "$ns"
  echo "    Chờ rollout status $target trong namespace $ns (timeout 10m)..."
  "$KUBECTL" rollout status "$target" -n "$ns" --timeout=10m
done

echo "Cut-over hoàn tất thành công cho toàn bộ danh sách."
exit 0
