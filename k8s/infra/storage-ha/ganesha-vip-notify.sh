#!/bin/bash
VIP=${VIP:-192.168.145.103}
PORT=${PORT:-2049}
DBUS_DEST=${DBUS_DEST:-org.ganesha.nfsd}
NODES=(data-master-1 data-master-2 data-master-3)
SELF=$(hostname)
RULE=(-d "$VIP" -p tcp --dport "$PORT" -m comment --comment ganesha-vip-block -j DROP)
block()   { iptables -C INPUT "${RULE[@]}" 2>/dev/null || iptables -I INPUT "${RULE[@]}"; }
unblock() { while iptables -C INPUT "${RULE[@]}" 2>/dev/null; do iptables -D INPUT "${RULE[@]}"; done; }
grace()   { dbus-send --print-reply --system --dest="$DBUS_DEST" /org/ganesha/nfsd/admin \
              org.ganesha.nfsd.admin.grace string:"$1"; }
case "$3" in
  MASTER)
    block
    for p in "${NODES[@]}"; do [ "$p" = "$SELF" ] || grace "5:$p" | logger -t ganesha-vip; done
    unblock ;;
  BACKUP|FAULT|STOP)
    block ;;
esac
exit 0
