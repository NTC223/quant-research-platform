#!/bin/sh
set -eu
DIR=$(dirname "$0")
BL=$DIR/blacklist.txt

filter_pem() {
  awk -v bl="$BL" '
    BEGIN { while ((getline l < bl) > 0) { split(l, a, " "); bad[a[1]] = 1 } }
    { sub(/\r$/, "") }
    /-----BEGIN CERTIFICATE-----/ { inb = 1; buf = $0 "\n"; body = ""; next }
    inb { buf = buf $0 "\n"; if ($0 ~ /-----END CERTIFICATE-----/) { inb = 0; if (!(body in bad)) printf "%s", buf; else n++ } else body = body $0; next }
    { print }
    END { if (n) print FILENAME ": bỏ " n " root" > "/dev/stderr" }
  ' "$1" > "$1.tmp"
  cat "$1.tmp" > "$1" && rm -f "$1.tmp"
}

if [ -f /etc/ca-certificates.conf ] && command -v update-ca-certificates >/dev/null; then
  sed -i -E 's#^(mozilla/(emSign_[^ ]*\.crt|Comodo_AAA_Services_root\.crt))$#!\1#' /etc/ca-certificates.conf
  update-ca-certificates --fresh >/dev/null 2>&1
elif [ -f /etc/ssl/certs/ca-certificates.crt ]; then
  filter_pem /etc/ssl/certs/ca-certificates.crt
fi

find / -xdev -type f -name cacert.pem 2>/dev/null | while read -r f; do filter_pem "$f"; done

find / -xdev -type f -name cacerts \( -path '*/security/*' -o -path '/etc/ssl/certs/java/*' \) 2>/dev/null | while read -r ks; do
  kt=$(dirname "$(dirname "$(dirname "$ks")")")/bin/keytool
  [ -x "$kt" ] || kt=$(command -v keytool || true)
  [ -n "$kt" ] || { echo "$ks: không có keytool, không vá được" >&2; exit 1; }
  bad_aliases() {
    "$kt" -list -rfc -keystore "$ks" -storepass changeit 2>/dev/null | awk -v bl="$BL" '
      BEGIN { while ((getline l < bl) > 0) { split(l, a, " "); bad[a[1]] = 1 } }
      { sub(/\r$/, "") }
      /^Alias name: / { alias = substr($0, 13) }
      /-----BEGIN CERTIFICATE-----/ { inb = 1; body = ""; next }
      /-----END CERTIFICATE-----/ { inb = 0; if (body in bad) print alias; next }
      inb { body = body $0 }
    '
  }
  bad_aliases | while read -r alias; do
    "$kt" -delete -alias "$alias" -keystore "$ks" -storepass changeit && echo "$ks: xoá $alias" >&2
  done
  left=$(bad_aliases)
  [ -z "$left" ] || { echo "$ks: vẫn còn $left" >&2; exit 1; }
done
