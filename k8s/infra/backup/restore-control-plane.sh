#!/usr/bin/env bash
set -euo pipefail

ETCD_DATA_DIR="${ETCD_DATA_DIR:-/var/lib/etcd}"
PKI_DEST="${PKI_DEST:-/etc/kubernetes/pki}"
export KUBECONFIG="${KUBECONFIG:-/etc/kubernetes/admin.conf}"
ETCD_IMAGE=registry.k8s.io/etcd:3.5.15-0
PKI_FILES="ca.crt ca.key sa.key sa.pub front-proxy-ca.crt front-proxy-ca.key etcd/ca.crt etcd/ca.key"
REAL_HOSTS="192.168.145.90 192.168.145.95 192.168.145.103 100.120.166.113"

SNAPSHOT="" PKI_SRC="" ENDPOINT="" DRILL=0 EXPECT_NS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --snapshot) SNAPSHOT="$2"; shift 2 ;;
    --pki) PKI_SRC="$2"; shift 2 ;;
    --endpoint) ENDPOINT="$2"; shift 2 ;;
    --drill) DRILL=1; shift ;;
    --expect-namespaces) EXPECT_NS="$2"; shift 2 ;;
    *) echo "tham số lạ: $1" >&2; exit 2 ;;
  esac
done
[ -f "$SNAPSHOT" ] && [ -d "$PKI_SRC" ] && [ -n "$ENDPOINT" ] || { echo "thiếu --snapshot, --pki hoặc --endpoint" >&2; exit 2; }
[ "$DRILL" = 0 ] || [ -n "$EXPECT_NS" ] || { echo "--drill cần --expect-namespaces" >&2; exit 2; }

if [ "$DRILL" = 1 ]; then
  for h in $REAL_HOSTS; do
    if ping -c1 -W2 "$h" >/dev/null 2>&1; then
      echo "dừng: VM còn thấy mạng thật ($h). Chuyển VM sang bridge cô lập trước." >&2
      exit 1
    fi
  done
fi
for f in $PKI_FILES; do
  [ -f "$PKI_SRC/$f" ] || { echo "thiếu PKI: $f" >&2; exit 1; }
done
if [ -d "$ETCD_DATA_DIR" ] && [ -n "$(ls -A "$ETCD_DATA_DIR")" ]; then
  echo "dừng: $ETCD_DATA_DIR đã có dữ liệu, không ghi đè" >&2
  exit 1
fi

export RESTORE_WORK="${RESTORE_WORK:-$(mktemp -d)}"
mkdir -p "$RESTORE_WORK"
cfg="$RESTORE_WORK/kubeadm.yaml"
node="$(hostname)"
cat > "$cfg" <<YAML
apiVersion: kubeadm.k8s.io/v1beta3
kind: InitConfiguration
localAPIEndpoint:
  advertiseAddress: "${ENDPOINT}"
nodeRegistration:
  name: "${node}"
---
apiVersion: kubeadm.k8s.io/v1beta3
kind: ClusterConfiguration
kubernetesVersion: v1.30.14
clusterName: kubernetes
controlPlaneEndpoint: "${ENDPOINT}:6443"
certificatesDir: ${PKI_DEST}
imageRepository: registry.k8s.io
networking:
  dnsDomain: cluster.local
  serviceSubnet: 10.96.0.0/12
etcd:
  local:
    dataDir: ${ETCD_DATA_DIR}
apiServer:
  certSANs:
    - "${ENDPOINT}"
  timeoutForControlPlane: 4m0s
  extraArgs:
    oidc-issuer-url: "https://login.sunstack.org/realms/internal"
    oidc-client-id: "kubernetes-mcp"
    oidc-username-claim: "preferred_username"
    oidc-username-prefix: "oidc:"
    oidc-groups-claim: "groups"
    oidc-groups-prefix: "oidc:"
YAML

for f in $PKI_FILES; do
  mode=600
  case "$f" in *.crt|*.pub) mode=644 ;; esac
  install -D -m "$mode" "$PKI_SRC/$f" "$PKI_DEST/$f"
done

kubeadm config images pull --config "$cfg" || echo "cảnh báo: không kéo được image, dùng ảnh có sẵn" >&2

cp "$SNAPSHOT" "$RESTORE_WORK/etcd.db"
ctr -n k8s.io run --rm --mount "type=bind,src=${RESTORE_WORK},dst=/work,options=rbind:rw" "$ETCD_IMAGE" "etcd-restore-$$" \
  etcdctl snapshot restore /work/etcd.db --data-dir /work/etcd --name "$node" \
  --initial-cluster "${node}=https://${ENDPOINT}:2380" --initial-advertise-peer-urls "https://${ENDPOINT}:2380"
mkdir -p "$(dirname "$ETCD_DATA_DIR")"
if [ -d "$ETCD_DATA_DIR" ]; then rmdir "$ETCD_DATA_DIR"; fi
mv "$RESTORE_WORK/etcd" "$ETCD_DATA_DIR"
chmod 700 "$ETCD_DATA_DIR"

kubeadm init --config "$cfg" --ignore-preflight-errors=DirAvailable--var-lib-etcd \
  --skip-phases=addon/coredns,addon/kube-proxy

[ "$DRILL" = 1 ] || exit 0

fail() { echo "DRILL control-plane: FAIL $1"; exit 1; }
ns=$(kubectl get namespaces -o name | wc -l)
[ "$ns" -ge "$EXPECT_NS" ] || fail "${ns} namespace, cần ít nhất ${EXPECT_NS}"
root_ca=$(kubectl -n default get configmap kube-root-ca.crt -o 'jsonpath={.data.ca\.crt}')
[ "$root_ca" = "$(cat "$PKI_DEST/ca.crt")" ] || fail "ca.crt khác kube-root-ca.crt trong etcd: PKI và snapshot không cùng cụm"
kubectl -n vault get secret vault-unseal-key -o name >/dev/null || fail "không đọc được Secret vault-unseal-key"
echo "DRILL control-plane: PASS ${ns} namespace, CA khớp etcd, có vault-unseal-key"
