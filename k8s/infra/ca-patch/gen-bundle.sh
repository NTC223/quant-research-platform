#!/bin/sh
set -eu
cd "$(dirname "$0")"
grep -E '^mozilla/' /etc/ca-certificates.conf | while read -r f; do cat "/usr/share/ca-certificates/$f"; done > ca-bundle.crt
awk '{print $1}' blacklist.txt | while read -r b; do
  if tr -d '\n' < ca-bundle.crt | grep -q "$b"; then echo "LỖI: bundle còn root bị cấm" >&2; exit 1; fi
done
echo "ca-bundle.crt: $(grep -c 'BEGIN CERT' ca-bundle.crt) root"
