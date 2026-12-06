#!/bin/bash
CONF=${1:-$(dirname "$0")/volumes.conf}
OLD=/mnt/old; NEW=/mnt/new
mkdir -p $OLD; mountpoint -q $OLD || mount -t glusterfs localhost:/vol_devops_storage $OLD || exit 1
rc_all=0
while read -r vol _size dirs; do
  name=${vol#vol_}; name=${name//_/-}
  mkdir -p $NEW/$name; mountpoint -q $NEW/$name || mount -t glusterfs localhost:/$vol $NEW/$name || exit 1
  set -- $dirs
  for d in "$@"; do
    if [ $# -eq 1 ]; then dst=$NEW/$name; else dst=$NEW/$name/$d; mkdir -p "$dst"; fi
    rsync -aHS --numeric-ids --delete "$OLD/$d/" "$dst/"; rc=$?
    if [ $rc -ne 0 ] && [ $rc -ne 24 ]; then echo "FAIL $d rc=$rc"; rc_all=1; continue; fi
    chown --reference="$OLD/$d" "$dst"; chmod --reference="$OLD/$d" "$dst"
    echo "ok $d -> $vol${dst#$NEW/$name} rc=$rc"
  done
done < <(grep -vE '^\s*(#|$)' "$CONF")
[ $rc_all -eq 0 ] && echo SYNC-DONE
