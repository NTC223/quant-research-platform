#!/bin/bash
set -euo pipefail
ROOT=${1:-/mnt/stage/import}
DIR=$(cd "$(dirname "$0")" && pwd)
ORDER=(200 201 202 190 193 195 196 197 194 198)
WAIT=${WAIT:-900}

has_disk() { qm config "$1" | grep -q '^scsi0:'; }

start() {
  for id in "$@"; do
    qm status "$id" | grep -q running && { echo "đang chạy $id"; continue; }
    qm start "$id" && echo "start $id"
  done
}

wait_tcp() {
  local t=0
  until timeout 3 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; do
    t=$((t + 5)); [ "$t" -ge "$WAIT" ] && { echo "HẾT GIỜ chờ $1:$2 — dừng, xem README 'Giai đoạn 3'" >&2; exit 1; }
    sleep 5
  done
  echo "mở $1:$2 (${t}s)"
}

for id in "${ORDER[@]}"; do
  has_disk "$id" && continue
  python3 "$DIR/import_disks.py" "$id" --root "$ROOT" --conf "$DIR/vms.conf" --dry-run >/dev/null \
    || { echo "VM $id chưa sẵn sàng (xem lỗi trên) — chưa import VM nào" >&2; exit 1; }
done

for id in "${ORDER[@]}"; do
  has_disk "$id" && { echo "đã có đĩa $id"; continue; }
  python3 "$DIR/import_disks.py" "$id" --root "$ROOT" --conf "$DIR/vms.conf"
done

start 200 201 202
wait_tcp 192.168.145.103 2049
start 190
wait_tcp 192.168.145.90 5000
start 193
wait_tcp 192.168.145.93 443
start 195
wait_tcp 192.168.145.95 6443
start 196 197
wait_tcp 192.168.145.96 10250
wait_tcp 192.168.145.97 10250
start 194 198

echo "XONG: 10 VM đang chạy. Mở phiên Claude mới trên k8s-master-1 để nghiệm thu (README 'Giai đoạn 3' + 'Giai đoạn 4')."
