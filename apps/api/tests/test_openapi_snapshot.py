import json
from pathlib import Path

from app.main import app

SNAPSHOT = Path(__file__).resolve().parent.parent / "openapi.json"

REGEN = (
    'PYTHONPATH="$PWD/packages:$PWD/apps/api" python scripts/gen_openapi.py'
)


def test_openapi_snapshot_is_current():
    assert SNAPSHOT.exists(), f"Thiếu {SNAPSHOT}. Sinh bằng:\n  {REGEN}"

    live = json.loads(json.dumps(app.openapi(), sort_keys=True))
    committed = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

    assert live == committed, (
        "apps/api/openapi.json đã cũ so với code. Chạy lại:\n"
        f"  {REGEN}\n"
        "rồi trong apps/web chạy `npm run gen:api`, và commit CẢ HAI file."
    )
