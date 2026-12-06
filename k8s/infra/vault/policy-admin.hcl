path "*" {
  capabilities = ["create", "read", "update", "delete", "list", "sudo", "patch"]
}

path "secret/data/*" {
  capabilities = ["create", "read", "update", "delete", "list", "sudo", "patch"]
}

path "secret/metadata/*" {
  capabilities = ["create", "read", "update", "delete", "list", "sudo", "patch"]
}

path "sys/raw" {
  capabilities = ["deny"]
}

path "sys/raw/*" {
  capabilities = ["deny"]
}

path "sys/seal" {
  capabilities = ["deny"]
}

path "sys/auth/oidc" {
  capabilities = ["deny"]
}

path "sys/auth/oidc/*" {
  capabilities = ["deny"]
}

path "sys/auth/token" {
  capabilities = ["deny"]
}

path "sys/auth/token/*" {
  capabilities = ["deny"]
}

path "auth/oidc/*" {
  capabilities = ["deny"]
}

path "auth/token/root" {
  capabilities = ["deny"]
}

path "sys/generate-root" {
  capabilities = ["deny"]
}

path "sys/generate-root/*" {
  capabilities = ["deny"]
}

path "sys/rekey/*" {
  capabilities = ["deny"]
}

path "sys/policies/acl/admin" {
  capabilities = ["deny"]
}

path "sys/policy/admin" {
  capabilities = ["deny"]
}

path "sys/remount" {
  capabilities = ["deny"]
}

path "identity/group/name/vault-admin" {
  capabilities = ["deny"]
}

path "identity/group/name/vault-reader" {
  capabilities = ["deny"]
}

path "identity/group-alias/*" {
  capabilities = ["deny"]
}
