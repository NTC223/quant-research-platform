#!/usr/bin/env bash
set -euo pipefail

TABLES=$(docker compose --env-file .env -f infra/docker-compose.yml exec -T trino \
  trino --catalog lakehouse --execute \
  "select table_name from lakehouse.information_schema.tables where table_schema='standardize'" \
  | tr -d '"')

EMPTY=""
for t in $TABLES; do
  [ -z "$t" ] && continue
  n=$(docker compose --env-file .env -f infra/docker-compose.yml exec -T trino \
      trino --catalog lakehouse --execute "select count(*) from standardize.$t" | tr -d '"')
  [ "$n" = "0" ] && EMPTY="$EMPTY $t"
done

EMPTY_TABLES="$EMPTY" python3 - <<'PYEOF'
import os
import re
import sys
from pathlib import Path

KEYWORDS = ["xanh vô điều kiện", "known blocked", "bảng rỗng", "empty by design"]
schema_dir = Path("analytics/dbt/models/standardize")
empty = os.environ["EMPTY_TABLES"].split()

blocks = {}
for path in schema_dir.rglob("schema.yml"):
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"\n  - name:\s*", text)
    for part in parts[1:]:
        name = part.split("\n")[0].strip()
        blocks[name] = (part, path)

failed = False
for table in empty:
    block, path = blocks.get(table, (None, None))
    if path is None:
        print(f"MISSING MODEL: {table} rỗng nhưng không có block nào trong schema.yml")
        failed = True
    else:
        lower = block.lower()
        if not any(k in lower for k in KEYWORDS):
            print(f"MISSING NOTE: {table} rỗng, block ở {path} không khai ghi chú rỗng/chặn")
            failed = True

print("OK: mọi bảng rỗng đều đã khai." if not failed else "FAILED")
sys.exit(1 if failed else 0)
PYEOF
