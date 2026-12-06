import ipaddress


def sel_match(sel, labels):
    if sel is None:
        return True
    for k, v in (sel.get("matchLabels") or {}).items():
        if labels.get(k) != v:
            return False
    for e in sel.get("matchExpressions") or []:
        k, op, vals = e["key"], e["operator"], e.get("values") or []
        if op == "In" and labels.get(k) not in vals:
            return False
        if op == "NotIn" and k in labels and labels[k] in vals:
            return False
        if op == "Exists" and k not in labels:
            return False
        if op == "DoesNotExist" and k in labels:
            return False
    return True


def policy_types(spec):
    return spec.get("policyTypes") or (["Ingress"] + (["Egress"] if spec.get("egress") else []))


def _peer_match(peer, policy_ns, other, pods):
    if "ipBlock" in peer:
        if other in pods:
            return False
        ip = ipaddress.ip_address(other)
        blk = peer["ipBlock"]
        return ip in ipaddress.ip_network(blk["cidr"]) and not any(
            ip in ipaddress.ip_network(c) for c in blk.get("except") or []
        )
    if other not in pods:
        return False
    ns, labels = pods[other]
    if "namespaceSelector" in peer:
        if not sel_match(peer["namespaceSelector"], {"kubernetes.io/metadata.name": ns}):
            return False
    elif ns != policy_ns:
        return False
    return sel_match(peer.get("podSelector"), labels)


def _port_match(rule, port, proto):
    ports = rule.get("ports")
    if not ports:
        return True
    return any(p.get("port") in (None, port) and p.get("protocol", "TCP") == proto for p in ports)


def allowed(policies, pods, direction, subject, other, port, proto="TCP"):
    ns, labels = pods[subject]
    selecting = [
        p
        for p in policies
        if p["metadata"]["namespace"] == ns
        and direction in policy_types(p["spec"])
        and sel_match(p["spec"]["podSelector"], labels)
    ]
    if not selecting:
        return True
    key, peer_key = ("ingress", "from") if direction == "Ingress" else ("egress", "to")
    for p in selecting:
        for rule in p["spec"].get(key) or []:
            peers = rule.get(peer_key)
            peer_ok = not peers or any(_peer_match(x, ns, other, pods) for x in peers)
            if peer_ok and _port_match(rule, port, proto):
                return True
    return False
