#!/bin/bash
set -euo pipefail
CONF=${1:-$(dirname "$0")/volumes.conf}
NODES=(data-master-1 data-master-2 data-master-3)
grep -vE '^\s*(#|$)' "$CONF" | while read -r vol _size _dirs; do
  name=${vol#vol_}; name=${name//_/-}
  if ! gluster volume info "$vol" >/dev/null 2>&1; then
    gluster volume create "$vol" replica 3 $(for n in "${NODES[@]}"; do echo "$n:/bricks/$name/brick"; done)
  fi
  gluster volume set "$vol" network.ping-timeout 10
  gluster volume set "$vol" nfs.disable on
  gluster volume set "$vol" features.cache-invalidation on
  gluster volume info "$vol" | grep -q "Status: Started" || gluster volume start "$vol"
done
gluster volume list
