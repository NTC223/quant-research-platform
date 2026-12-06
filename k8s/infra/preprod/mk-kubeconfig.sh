#!/usr/bin/env bash
set -euo pipefail

SERVER="${PREPROD_SERVER:-https://192.168.145.105:6443}"
KC="${KUBECTL:-kubectl}"

: "${KUBECONFIG:?KUBECONFIG (admin pre-prod) là bắt buộc}"

TOKEN="$($KC -n kube-system get secret ci-deployer-token -o jsonpath='{.data.token}' | base64 -d)"
CA_B64="$($KC -n kube-system get secret ci-deployer-token -o jsonpath='{.data.ca\.crt}')"
if [ -z "$TOKEN" ] || [ -z "$CA_B64" ]; then
  echo "Error: Secret ci-deployer-token chưa có token/ca.crt (đã apply rbac.yaml chưa?)" >&2
  exit 1
fi

cat <<KUBE
apiVersion: v1
kind: Config
clusters:
  - name: preprod
    cluster:
      server: ${SERVER}
      certificate-authority-data: ${CA_B64}
users:
  - name: ci-deployer
    user:
      token: ${TOKEN}
contexts:
  - name: preprod
    context:
      cluster: preprod
      user: ci-deployer
current-context: preprod
KUBE
