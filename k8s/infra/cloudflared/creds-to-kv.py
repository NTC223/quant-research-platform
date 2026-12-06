#!/usr/bin/env python3
from __future__ import annotations

import json
import sys

REQUIRED = ("AccountTag", "TunnelID", "TunnelSecret")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Cách dùng: creds-to-kv.py <credentials.json>", file=sys.stderr)
        return 2
    with open(argv[1]) as f:
        raw = f.read()
    try:
        creds = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"Lỗi: {argv[1]} không phải JSON: {e}", file=sys.stderr)
        return 2
    missing = [k for k in REQUIRED if not (isinstance(creds, dict) and creds.get(k))]
    if missing:
        print(f"Lỗi: {argv[1]} thiếu khoá {', '.join(missing)}", file=sys.stderr)
        return 2
    print(json.dumps({"credentials.json": raw, "tunnel-id": creds["TunnelID"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
