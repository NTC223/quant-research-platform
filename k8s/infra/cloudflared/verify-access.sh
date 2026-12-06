#!/usr/bin/env bash
set -u
CURL=${CURL:-curl}
DOH_URL=${DOH_URL-https://1.1.1.1/dns-query}
DOH=()
[ -n "$DOH_URL" ] && DOH=(--doh-url "$DOH_URL")
ISSUER="https://auth.sunstack.org/realms/data-platform"
fail=0

check() {
  local want=$1 desc=$2; shift 2
  local got
  got=$("$CURL" -s -o /dev/null --max-time 15 -w '%{http_code}' "${DOH[@]}" "$@")
  if [ "$got" = "$want" ]; then
    printf 'OK   %-62s %s\n' "$desc" "$got"
  else
    printf 'FAIL %-62s %s (kỳ vọng %s)\n' "$desc" "$got" "$want"
    fail=1
  fi
}

for h in airflow flower minio spark trino grafana superset vault keycloak portal login mcp; do
  check 403 "M1 $h.sunstack.org (Access chặn)" "https://$h.sunstack.org/"
done

check 200 "M2 well-known realm data-platform" "$ISSUER/.well-known/openid-configuration"
got_issuer=$("$CURL" -s --max-time 15 "${DOH[@]}" "$ISSUER/.well-known/openid-configuration" \
  | python3 -c 'import sys, json; print(json.load(sys.stdin).get("issuer", ""))' 2>/dev/null)
if [ "$got_issuer" = "$ISSUER" ]; then
  printf 'OK   %-62s %s\n' "M2 issuer" "$got_issuer"
else
  printf 'FAIL %-62s %s (kỳ vọng %s)\n' "M2 issuer" "$got_issuer" "$ISSUER"
  fail=1
fi
for p in /admin/ /realms/master/ "/realms;foo/master/" /realms/data-platform/../master/ /realms/%2e%2e/master/ \
         /realms/data-platform%2F..%2Fmaster/ "/realms/data-platform/..;/master/" "/resources/..;/realms/master/"; do
  check 404 "M2 auth$p" --path-as-is "https://auth.sunstack.org$p"
done

for p in /admin /api/v1/admin/keycloak/users; do
  check 403 "M3 alpha$p" "https://alpha.sunstack.org$p"
done
check 302 "M3 alpha/admins (mở từ 2026-11-03) -> đăng nhập" "https://alpha.sunstack.org/admins"

check 302 "web alpha.sunstack.org -> đăng nhập" "https://alpha.sunstack.org/"
check 301 "http -> https" "http://alpha.sunstack.org/"

exit "$fail"
