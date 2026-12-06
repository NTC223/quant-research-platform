#!/usr/bin/env bash
set -euo pipefail

K3S_VERSION="v1.30.14+k3s1"
TLS_SAN="192.168.145.105"
HERE="$(cd "$(dirname "$0")" && pwd)"
TPL="${REGISTRIES_TPL:-$HERE/registries.yaml.tpl}"

if [ ! -f /etc/rancher/k3s/registry-ca.crt ]; then
  echo "Error: /etc/rancher/k3s/registry-ca.crt chưa có (make preprod-k3s đặt trước khi chạy script)" >&2
  exit 1
fi

install -d -m 755 /etc/rancher/k3s
install -m 600 "$TPL" /etc/rancher/k3s/registries.yaml

curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$K3S_VERSION" sh -s - server \
  --disable traefik \
  --write-kubeconfig-mode 600 \
  --tls-san "$TLS_SAN"

systemctl is-active --quiet k3s
echo "k3s $K3S_VERSION sẵn sàng"
