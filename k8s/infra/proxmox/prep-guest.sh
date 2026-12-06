#!/bin/bash
set -euo pipefail
IFACE=ens33
DIR=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "cần sudo" >&2; exit 1; }
MAC=$(cat /sys/class/net/$IFACE/address)

echo "host=$(hostname) mac=$MAC fw=$([ -d /sys/firmware/efi ] && echo UEFI || echo BIOS)"
lsblk -dbno NAME,SIZE,TYPE | awk '$3=="disk" && $2>=1073741824 {printf "disk %s %.0fG\n",$1,$2/1073741824}'

python3 "$DIR/netplan_pin.py" "$IFACE" "$MAC" /etc/netplan/*.yaml
netplan generate
GEN=$(grep -rli "$MAC" /run/systemd/network/ /run/udev/rules.d/ 2>/dev/null || true)
[ -n "$GEN" ] && grep -qE "Name=$IFACE|NAME=\"$IFACE\"" $GEN \
  || { echo "netplan generate không sinh luật đổi tên $IFACE theo $MAC" >&2; exit 1; }

if ! lsinitramfs "/boot/initrd.img-$(uname -r)" | grep virtio_scsi >/dev/null; then
  for m in virtio_pci virtio_scsi virtio_net; do grep -qx "$m" /etc/initramfs-tools/modules || echo "$m" >> /etc/initramfs-tools/modules; done
  update-initramfs -u
fi

dpkg -s qemu-guest-agent >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y qemu-guest-agent >/dev/null

echo "OK $(hostname) $MAC"
