#!/bin/bash
set -euo pipefail
[ $# -ge 2 ] || { echo "Dùng: $0 <tên-node> key=value ..." >&2; exit 2; }
umask 077
f=${TELEPORT_YAML:-/etc/teleport.yaml}; name=$1; shift
cp -n "$f" "$f.bak-rename"
awk -v name="$name" -v labels="$*" '
function put_labels(   n,a,i,kv) { n=split(labels,a," "); for(i=1;i<=n;i++){split(a[i],kv,"="); print "    " kv[1] ": " kv[2]} }
function is_set(k,   n,a,i,kv) { n=split(labels,a," "); for(i=1;i<=n;i++){split(a[i],kv,"="); if(kv[1]==k) return 1} return 0 }
/^[^ #]/ { sec=$1; inl=0 }
sec=="teleport:" && /^  nodename:/ { next }
{ if (inl && /^    [^ ]/) { k=$1; sub(/:$/,"",k); if (is_set(k)) next } else if (inl && !/^ *#/) inl=0 }
sec=="ssh_service:" && /^  labels:/ { print; put_labels(); inl=1; next }
{ print }
/^teleport:/ { print "  nodename: " name }
' "$f" > "$f.tmp"
if ! sed -n '/^ssh_service:/,/^[a-z]/p' "$f.tmp" | grep -q '^  labels:'; then
  ins=$(printf '  labels:'; for kv in "$@"; do printf '\\n    %s: %s' "${kv%%=*}" "${kv#*=}"; done)
  sed -i "/^ssh_service:/a\\$ins" "$f.tmp"
fi
teleport configure --test "$f.tmp" >/dev/null
cat "$f.tmp" > "$f"; rm -f "$f.tmp"
sed -n '/^  nodename:/p;/^  labels:/,/^  [a-z]/p' "$f"
