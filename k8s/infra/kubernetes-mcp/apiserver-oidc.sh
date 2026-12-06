#!/bin/bash
set -euo pipefail

MANIFEST=/etc/kubernetes/manifests/kube-apiserver.yaml
BACKUP=/root/kube-apiserver.yaml.bak-$(date +%Y%m%d-%H%M%S)
KUBECTL="kubectl --kubeconfig /etc/kubernetes/admin.conf"

[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng root (sudo)" >&2; exit 1; }

persist_kubeadm_config() {
  local cur
  cur=$($KUBECTL -n kube-system get cm kubeadm-config -o jsonpath='{.data.ClusterConfiguration}')
  if printf '%s' "$cur" | grep -q 'oidc-issuer-url'; then
    echo "kubeadm-config đã có cờ OIDC."; return 0
  fi
  local new
  new=$(mktemp /root/kubeadm-clusterconfig.new.XXXXXX)
  printf '%s' "$cur" | python3 - "$new" <<'EOF'
import sys
import yaml

src = sys.stdin.read()
lines = src.split("\n")
i = lines.index("apiServer:")
lines[i + 1 : i + 1] = [
    "  # 2026-10-28: OIDC Keycloak realm internal cho kubernetes-mcp-server (passthrough), k8s/infra/kubernetes-mcp/apiserver-oidc.sh",
    "  extraArgs:",
    '    oidc-issuer-url: "https://login.sunstack.org/realms/internal"',
    '    oidc-client-id: "kubernetes-mcp"',
    '    oidc-username-claim: "preferred_username"',
    '    oidc-username-prefix: "oidc:"',
    '    oidc-groups-claim: "groups"',
    '    oidc-groups-prefix: "oidc:"',
]
text = "\n".join(lines)
d, old = yaml.safe_load(text), yaml.safe_load(src)
assert all(isinstance(v, str) for v in d["apiServer"]["extraArgs"].values())
assert {k: v for k, v in d.items() if k != "apiServer"} == {k: v for k, v in old.items() if k != "apiServer"}
open(sys.argv[1], "w").write(text)
EOF
  $KUBECTL -n kube-system create cm kubeadm-config --from-file=ClusterConfiguration="$new" --dry-run=client -o yaml \
    | $KUBECTL -n kube-system patch cm kubeadm-config --type merge --patch-file /dev/stdin
  rm -f "$new"
}

if grep -q -- '--oidc-issuer-url' "$MANIFEST"; then
  echo "Đã có --oidc-issuer-url trong $MANIFEST, không làm gì."; grep -- '--oidc-' "$MANIFEST"
  persist_kubeadm_config; exit 0
fi

if ! grep -qE '^[^#]*[[:space:]]login\.sunstack\.org([[:space:]]|$)' /etc/hosts; then
  cp -p /etc/hosts /root/hosts.bak-$(date +%Y%m%d-%H%M%S)
  echo "192.168.145.93 login.sunstack.org  # kube-apiserver OIDC (kubernetes-mcp), đi vòng Cloudflare Access" >> /etc/hosts
fi
curl -fsS --max-time 10 https://login.sunstack.org/realms/internal/.well-known/openid-configuration \
  | grep -q '"issuer":"https://login.sunstack.org/realms/internal"' \
  || { echo "Node không lấy được discovery của issuer qua https://login.sunstack.org — dừng, chưa sửa manifest." >&2; exit 1; }

cp -p "$MANIFEST" "$BACKUP"
echo "Sao lưu manifest: $BACKUP"
NEW=$(mktemp /root/kube-apiserver.yaml.new.XXXXXX)
python3 - "$MANIFEST" "$NEW" <<'EOF'
import sys
import yaml

src, dst = sys.argv[1], sys.argv[2]
flags = [
    "--oidc-issuer-url=https://login.sunstack.org/realms/internal",
    "--oidc-client-id=kubernetes-mcp",
    "--oidc-username-claim=preferred_username",
    "--oidc-username-prefix=oidc:",
    "--oidc-groups-claim=groups",
    "--oidc-groups-prefix=oidc:",
]
lines = open(src).read().split("\n")
(i,) = [n for n, l in enumerate(lines) if l.strip() == "- kube-apiserver"]
ind = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
lines[i + 1 : i + 1] = [f'{ind}- "{f}"' for f in flags]
text = "\n".join(lines)

old_cmd = yaml.safe_load(open(src))["spec"]["containers"][0]["command"]
cmd = yaml.safe_load(text)["spec"]["containers"][0]["command"]
bad = [c for c in cmd if not isinstance(c, str)]
assert not bad, f"phần tử command không phải chuỗi: {bad}"
assert cmd == [old_cmd[0]] + flags + old_cmd[1:], "command mới khác dự kiến"
open(dst, "w").write(text)
print("Manifest mới hợp lệ: command có", len(cmd), "phần tử, tất cả là chuỗi")
EOF
$KUBECTL create --dry-run=server -f "$NEW" -o name >/dev/null \
  || { echo "apiserver từ chối manifest mới — dừng, manifest chưa bị đụng. File: $NEW" >&2; exit 1; }
cp "$NEW" "$MANIFEST" && rm -f "$NEW"
grep -- '--oidc-' "$MANIFEST"

echo "Chờ kubelet dựng lại kube-apiserver..."
sleep 20
for _ in $(seq 1 32); do
  if $KUBECTL get --raw /readyz >/dev/null 2>&1 \
     && $KUBECTL -n kube-system get pod -l component=kube-apiserver -o jsonpath='{.items[0].spec.containers[0].command}' | grep -q oidc-issuer-url; then
    echo "OK: kube-apiserver ready với OIDC."; persist_kubeadm_config; exit 0
  fi
  sleep 5
done

echo "kube-apiserver KHÔNG ready sau 180s — khôi phục $BACKUP" >&2
cp -p "$BACKUP" "$MANIFEST"
exit 1
