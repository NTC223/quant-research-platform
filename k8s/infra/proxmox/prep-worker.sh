#!/bin/bash
set -euo pipefail
CA=${1:?đường dẫn registry-ca.crt}
[ -f "$CA" ] || { echo "không thấy $CA" >&2; exit 2; }

swapoff -a
sed -i -E '/\sswap\s/s/^([^#])/#\1/' /etc/fstab

printf 'overlay\nbr_netfilter\n' > /etc/modules-load.d/k8s.conf
modprobe overlay
modprobe br_netfilter
cat > /etc/sysctl.d/99-k8s.conf <<'SYS'
net.ipv4.ip_forward = 1
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
SYS
sysctl --system >/dev/null

apt-get update -q
apt-get install -y -q ca-certificates curl gpg nfs-common
install -d -m 755 /etc/apt/keyrings

curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
echo "deb [signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu jammy stable" > /etc/apt/sources.list.d/docker.list
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.30/deb/Release.key | gpg --dearmor --yes -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg
echo "deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v1.30/deb/ /" > /etc/apt/sources.list.d/kubernetes.list
apt-get update -q
apt-get install -y -q --allow-downgrades "containerd.io=1.7.27-*" "kubelet=1.30.14-*" "kubeadm=1.30.14-*" "kubectl=1.30.14-*"
apt-mark hold containerd.io kubelet kubeadm kubectl

containerd config default > /etc/containerd/config.toml
sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
grep -q 'SystemdCgroup = true' /etc/containerd/config.toml

for root in emSign_ECC_Root_CA_-_C3 emSign_ECC_Root_CA_-_G3 emSign_Root_CA_-_C1 emSign_Root_CA_-_G1 Comodo_AAA_Services_root; do
  sed -i "s#^mozilla/$root.crt#!mozilla/$root.crt#" /etc/ca-certificates.conf
done
install -m 644 "$CA" /usr/local/share/ca-certificates/registry-ca.crt
update-ca-certificates
systemctl enable --now containerd
systemctl restart containerd

grep -q 'gitlab.sunstack.org' /etc/hosts || echo '192.168.145.93 gitlab.sunstack.org' >> /etc/hosts

echo "Xong. Bước tiếp: join (add-worker.md mục 4)"
