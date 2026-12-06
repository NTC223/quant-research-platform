#!/bin/bash
set -euo pipefail
NODES=(data-master-1 data-master-2 data-master-3)
SELF=$(hostname)
BASE=/run/gluster/shared_storage/nfs-ganesha
mountpoint -q /run/gluster/shared_storage || { echo "shared_storage chưa mount"; exit 1; }
systemctl is-active -q nfs-ganesha && { echo "dừng nfs-ganesha trước"; exit 1; }
for n in "${NODES[@]}"; do mkdir -p "$BASE/$n/v4recov" "$BASE/$n/v4old"; done
for p in "${NODES[@]}"; do [ "$p" = "$SELF" ] || ln -sfn "$BASE/$p" "$BASE/$SELF/$p"; done
if [ -d /var/lib/nfs/ganesha ] && [ ! -L /var/lib/nfs/ganesha ]; then
  mv /var/lib/nfs/ganesha /var/lib/nfs/ganesha.local-$(date +%Y%m%d%H%M)
fi
ln -sfn "$BASE/$SELF" /var/lib/nfs/ganesha
ls -la "$BASE/$SELF" /var/lib/nfs/ganesha
