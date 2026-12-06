if ! vault read sys/auth/oidc >/dev/null 2>&1; then
  vault auth enable oidc || exit 1
fi

vault kv get -field=VAULT_CLIENT_SECRET secret/auth/keycloak-service-clients >/dev/null || exit 1
vault kv get -field=VAULT_CLIENT_SECRET secret/auth/keycloak-service-clients | \
  vault write auth/oidc/config \
    oidc_discovery_url=https://login.sunstack.org/realms/internal \
    oidc_client_id=vault \
    oidc_client_secret=- \
    default_role=default || exit 1

vault write auth/oidc/role/default - <<'EOF' || exit 1
{
  "role_type": "oidc",
  "user_claim": "preferred_username",
  "groups_claim": "groups",
  "oidc_scopes": ["openid", "profile", "email"],
  "allowed_redirect_uris": ["https://vault.sunstack.org/ui/vault/auth/oidc/oidc/callback", "http://localhost:8250/oidc/callback"],
  "bound_claims_type": "glob",
  "bound_claims": {"groups": ["vault-*"]},
  "token_ttl": "1h",
  "token_max_ttl": "8h",
  "token_policies": ["default"]
}
EOF

accessor=$(vault read -field=accessor sys/auth/oidc) || exit 1
[ -n "$accessor" ] || { echo "Error: không đọc được accessor của oidc/" >&2; exit 1; }

for pair in vault-reader:reader vault-admin:admin; do
  g=${pair%%:*}
  p=${pair##*:}
  vault write identity/group name="$g" type=external policies="$p" >/dev/null || exit 1
  gid=$(vault read -field=id "identity/group/name/$g") || exit 1
  [ -n "$gid" ] || { echo "Error: không đọc được id của group $g" >&2; exit 1; }
  if ! vault read -field=alias "identity/group/name/$g" | grep -q mount_accessor; then
    vault write identity/group-alias name="$g" mount_accessor="$accessor" canonical_id="$gid" >/dev/null || exit 1
  fi
done
