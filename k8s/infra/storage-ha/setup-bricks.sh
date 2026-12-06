#!/bin/bash
set -euo pipefail
DISK=${1:-/dev/sdc}
CONF=${2:-$(dirname "$0")/volumes.conf}
VG=vg_bricks
if ! vgs $VG >/dev/null 2>&1; then
  [ -z "$(blkid -o value -s TYPE "$DISK" 2>/dev/null)" ] || { echo "$DISK đã có chữ ký — không đụng"; exit 1; }
  pvcreate "$DISK"; vgcreate $VG "$DISK"
fi
grep -vE '^\s*(#|$)' "$CONF" | while read -r vol size _dirs; do
  name=${vol#vol_}; name=${name//_/-}
  lv=lv_${vol#vol_}
  lvs $VG/$lv >/dev/null 2>&1 || lvcreate -y -n "$lv" -L "$size" $VG
  dev=/dev/$VG/$lv
  [ -n "$(blkid -o value -s TYPE "$dev" 2>/dev/null)" ] || mkfs.xfs -q -i size=512 "$dev"
  mkdir -p "/bricks/$name"
  uuid=$(blkid -o value -s UUID "$dev")
  grep -q "$uuid" /etc/fstab || echo "UUID=$uuid /bricks/$name xfs defaults,noatime 0 0" >> /etc/fstab
  mountpoint -q "/bricks/$name" || mount "/bricks/$name"
  mkdir -p "/bricks/$name/brick"
done
vgs $VG; lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT "$DISK"
