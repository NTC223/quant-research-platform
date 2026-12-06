from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ARTIFACT_DIR = Path("artifacts/parity")
COMPOSE = [
    "docker", "compose", "--env-file", ".env",
    "-f", "infra/docker-compose.yml", "exec", "-T", "trino",
    "trino", "--output-format", "TSV", "--execute",
]


def trino(sql: str) -> list[list[str]]:
    out = subprocess.run(COMPOSE + [sql], capture_output=True, text=True, check=True)
    return [line.split("\t") for line in out.stdout.strip().splitlines() if line]


def list_tables(schema: str) -> list[str]:
    rows = trino(
        f"select table_name from lakehouse.information_schema.tables "
        f"where table_schema = '{schema}' order by table_name"
    )
    return [r[0] for r in rows]


def fingerprint(table: str, schema: str) -> dict[str, object]:
    cols = trino(
        f"select column_name, data_type from lakehouse.information_schema.columns "
        f"where table_schema = '{schema}' and table_name = '{table}' "
        f"order by ordinal_position"
    )

    if not cols:
        n = trino(f"select count(*) from lakehouse.{schema}.{table}")[0][0]
        return {"rows": int(n)}

    col_exprs = []
    for r in cols:
        name = r[0]
        typ = r[1]
        if "timestamp" in typ:
            col_exprs.append(f"cast({name} as varchar)")
        else:
            col_exprs.append(name)

    col_str = ", ".join(col_exprs)
    sql = (
        f"select count(*), to_hex(checksum(cast(row({col_str}) as json))) "
        f"from lakehouse.{schema}.{table}"
    )
    res = trino(sql)[0]
    n = res[0]
    ck = res[1] if len(res) > 1 else None
    return {
        "rows": int(n),
        "checksum": ck,
        "schema": [f"{r[0]}:{r[1]}" for r in cols],
    }


def capture(label: str, schema: str) -> None:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    snap = {t: fingerprint(t, schema) for t in list_tables(schema)}
    path = ARTIFACT_DIR / f"{label}.json"
    path.write_text(json.dumps(snap, indent=2, sort_keys=True))
    print(f"captured {len(snap)} tables -> {path}")


def compare(a: str, b: str) -> int:
    sa = json.loads((ARTIFACT_DIR / f"{a}.json").read_text())
    sb = json.loads((ARTIFACT_DIR / f"{b}.json").read_text())
    drift = []
    for t in sorted(set(sa) | set(sb)):
        fa, fb = sa.get(t), sb.get(t)
        if fa is None or fb is None:
            drift.append((t, fa, fb))
            continue
        shared = set(fa) & set(fb)
        if any(fa[k] != fb[k] for k in shared):
            drift.append((t, {k: fa[k] for k in shared}, {k: fb[k] for k in shared}))
    if not drift:
        print(f"PARITY OK — {len(sa)} tables identical")
        return 0
    print(f"PARITY DRIFT — {len(drift)} table(s):")
    for t, fa, fb in drift:
        print(f"  {t}\n    {a}: {fa}\n    {b}: {fb}")
    return 1


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "capture":
        capture(sys.argv[2], sys.argv[3])
    elif cmd == "compare":
        sys.exit(compare(sys.argv[2], sys.argv[3]))
    else:
        raise SystemExit(f"unknown command: {cmd}")
