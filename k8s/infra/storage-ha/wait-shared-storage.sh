#!/bin/bash
for i in $(seq 1 360); do
  mountpoint -q /run/gluster/shared_storage && exit 0
  mount /run/gluster/shared_storage 2>/dev/null
  mountpoint -q /run/gluster/shared_storage && exit 0
  sleep 5
done
echo "shared storage vẫn chưa mount sau 30 phút" >&2
exit 1
