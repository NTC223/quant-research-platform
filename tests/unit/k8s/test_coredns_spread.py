from pathlib import Path
import subprocess

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
PATCH = K8S_DIR / "infra" / "coredns" / "scheduling-patch.yaml"

DNS_SELECTOR = {"matchExpressions": [{"key": "k8s-app", "operator": "In", "values": ["kube-dns"]}]}


def _pod() -> dict:
    return yaml.safe_load(PATCH.read_text())["spec"]["template"]["spec"]


def test_patch_keeps_kubeadm_tolerations_and_adds_remote():
    tols = _pod()["tolerations"]
    assert {"key": "CriticalAddonsOnly", "operator": "Exists"} in tols
    assert {"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"} in tols
    assert {"key": "alpha.sunstack.org/site", "operator": "Equal", "value": "remote", "effect": "NoSchedule"} in tols


def test_patch_affinity_excludes_master4_prefers_lan():
    na = _pod()["affinity"]["nodeAffinity"]
    exprs = [t["matchExpressions"] for t in na["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"]]
    assert exprs == [
        [{"key": "alpha.sunstack.org/site", "operator": "NotIn", "values": ["remote"]}],
        [{"key": "alpha.sunstack.org/offload", "operator": "In", "values": ["true"]}],
    ]
    (pref,) = na["preferredDuringSchedulingIgnoredDuringExecution"]
    assert pref["preference"]["matchExpressions"] == [
        {"key": "alpha.sunstack.org/site", "operator": "In", "values": ["lan"]}
    ]


def test_patch_hard_anti_affinity_one_dns_pod_per_node():
    paa = _pod()["affinity"]["podAntiAffinity"]
    (term,) = paa["requiredDuringSchedulingIgnoredDuringExecution"]
    assert term["topologyKey"] == "kubernetes.io/hostname"
    assert term["labelSelector"] == DNS_SELECTOR
    assert "preferredDuringSchedulingIgnoredDuringExecution" in paa
    assert paa["preferredDuringSchedulingIgnoredDuringExecution"] is None


def test_make_coredns_spread_uses_merge_patch_and_waits():
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "coredns-spread"],
                         capture_output=True, text=True, check=True)
    out = res.stdout
    assert "patch deployment coredns" in out and "-n kube-system" in out
    assert "--type merge" in out and "infra/coredns/scheduling-patch.yaml" in out
    assert "rollout status deployment/coredns" in out
