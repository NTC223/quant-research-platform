import base64, json, os, re, ssl, sys, tarfile, urllib.request, urllib.error

PEM_RE = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
BL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blacklist.txt")
DERS = {}
for line in open(BL):
    b64, _, name = line.partition("#")
    DERS[name.strip()] = base64.b64decode(b64.strip())
CRITICAL = {"Comodo_AAA_Services_root", "emSign_ECC_Root_CA_-_G3"}
WANT = re.compile(r"(^|/)(etc/ssl/certs/ca-certificates\.crt|etc/ssl/cert\.pem|etc/pki/tls/certs/ca-bundle\.crt"
                  r"|etc/pki/ca-trust/extracted/pem/tls-ca-bundle\.pem|certifi/cacert\.pem|botocore/cacert\.pem"
                  r"|lib/security/cacerts|etc/ssl/certs/java/cacerts)$")
CTX = ssl.create_default_context()
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"])
TOKENS = {}


def parse_ref(ref):
    if "@" in ref:
        name, tag = ref.split("@")
        if ":" in name.rsplit("/", 1)[-1]:
            name = name.rsplit(":", 1)[0]
    elif ":" in ref.rsplit("/", 1)[-1]:
        name, tag = ref.rsplit(":", 1)
    else:
        name, tag = ref, "latest"
    first = name.split("/")[0]
    if "." in first or ":" in first:
        reg, repo = first, name[len(first) + 1:]
    else:
        reg, repo = "registry-1.docker.io", name
    if reg in ("docker.io",):
        reg = "registry-1.docker.io"
    if reg == "registry-1.docker.io" and "/" not in repo:
        repo = "library/" + repo
    return reg, repo, tag


def get(reg, repo, path, accept=None, stream=False):
    url = f"https://{reg}/v2/{repo}/{path}"
    for _ in range(2):
        h = {}
        if accept:
            h["Accept"] = accept
        if (reg, repo) in TOKENS:
            h["Authorization"] = "Bearer " + TOKENS[(reg, repo)]
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=h), context=CTX, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            p = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate", "")))
            q = f"{p['realm']}?service={p.get('service', '')}&scope=repository:{repo}:pull"
            j = json.load(urllib.request.urlopen(q, context=CTX, timeout=30))
            TOKENS[(reg, repo)] = j.get("token") or j.get("access_token")
    raise RuntimeError("auth failed")


def manifest(reg, repo, tag):
    m = json.load(get(reg, repo, f"manifests/{tag}", ACCEPT))
    if "manifests" in m:
        d = next(x for x in m["manifests"] if x.get("platform", {}).get("architecture") == "amd64"
                 and x.get("platform", {}).get("os") == "linux")
        m = json.load(get(reg, repo, f"manifests/{d['digest']}", ACCEPT))
    return m


def check(data):
    found = [k for k, der in DERS.items() if der in data]
    if not found:
        for blk in PEM_RE.findall(data):
            try:
                der = base64.b64decode(b"".join(blk.split()))
            except Exception:
                continue
            found += [k for k, d in DERS.items() if d == der]
    return sorted(set(found))


def scan(ref):
    reg, repo, tag = parse_ref(ref)
    layers = manifest(reg, repo, tag)["layers"]
    seen, out = set(), []
    for L in reversed(layers):
        mode = "r|*"
        if "zstd" in L["mediaType"]:
            out.append(("?", "layer zstd — bỏ qua", []))
            continue
        with get(reg, repo, f"blobs/{L['digest']}") as r, tarfile.open(fileobj=r, mode=mode) as tf:
            for ti in tf:
                n = ti.name.lstrip("./")
                base = n.rsplit("/", 1)[-1]
                if base.startswith(".wh."):
                    seen.add(n.rsplit("/", 1)[0] + "/" + base[4:] if "/" in n else base[4:])
                    continue
                if n in seen or not WANT.search(n):
                    continue
                seen.add(n)
                if ti.issym() or ti.islnk():
                    out.append((n, "-> " + ti.linkname, None))
                elif ti.isfile():
                    out.append((n, f"{ti.size}B", check(tf.extractfile(ti).read())))
    return out


for ref in [l.strip() for l in open(sys.argv[1]) if l.strip()]:
    try:
        res = scan(ref)
        bad = [r for r in res if r[2] and CRITICAL & set(r[2]) and "pip/_vendor/" not in r[0]]
        print(("DÍNH " if bad else ("ok   " if res else "??   ")) + ref, flush=True)
        for n, info, f in res:
            print(f"      {n} [{info}] {'CÒN: ' + ','.join(f) if f else ('sạch' if f == [] else '')}", flush=True)
    except Exception as e:
        print(f"ERR {ref}: {type(e).__name__}: {e}", flush=True)
