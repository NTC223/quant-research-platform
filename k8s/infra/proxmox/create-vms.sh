#!/bin/bash
set -euo pipefail
CONF=${1:-$(dirname "$0")/vms.conf}
QM=${QM:-qm}

startup_order() {
  case $1 in
    data-master-*) echo "order=1,up=60" ;; registry) echo "order=2,up=60" ;; loadbalancer) echo "order=3" ;;
    k8s-master-1) echo "order=4" ;; k8s-master-*|k8s-worker-*) echo "order=5" ;; *) echo "order=6" ;;
  esac
}

grep -vE '^\s*(#|$)' "$CONF" | while read -r vmid name _ip cores mem mac _disks; do
  if $QM status "$vmid" >/dev/null 2>&1; then
    echo "skip $vmid $name (đã có)"; continue
  fi
  $QM create "$vmid" --name "$name" --cores "$cores" --memory "$mem" --balloon "$mem" --cpu host --machine q35 \
    --bios seabios --ostype l26 --scsihw virtio-scsi-single --net0 "virtio=$mac,bridge=vmbr1" \
    --agent enabled=1 --onboot 1 --startup "$(startup_order "$name")"
  echo "created $vmid $name"
done
