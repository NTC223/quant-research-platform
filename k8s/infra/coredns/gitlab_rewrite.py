import json
import re
import sys

REWRITE_LINE = (
    "rewrite name exact gitlab.sunstack.org "
    "ingress-nginx-controller.ingress-nginx.svc.cluster.local answer auto"
)

_K8S_BLOCK = re.compile(r"^(?P<indent>[ \t]*)kubernetes[ \t]+cluster\.local\b.*\{[ \t]*$")


def add_gitlab_rewrite(corefile: str) -> str:
    lines = corefile.split("\n")
    if any(ln.strip() == REWRITE_LINE for ln in lines):
        return corefile
    for i, ln in enumerate(lines):
        m = _K8S_BLOCK.match(ln)
        if m:
            lines.insert(i, m.group("indent") + REWRITE_LINE)
            return "\n".join(lines)
    raise ValueError("Corefile không có khối `kubernetes cluster.local ... {` — không chèn rewrite")


def main() -> None:
    cm = json.load(sys.stdin)
    cm["data"]["Corefile"] = add_gitlab_rewrite(cm["data"]["Corefile"])
    for key in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        cm["metadata"].pop(key, None)
    json.dump(cm, sys.stdout)


if __name__ == "__main__":
    main()
