import json
from pathlib import Path

from app.main import app

OUT = Path(__file__).resolve().parent.parent / "apps" / "api" / "openapi.json"


def main() -> None:
    schema = app.openapi()
    OUT.write_text(
        json.dumps(schema, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    n_paths = len(schema["paths"])
    n_schemas = len(schema.get("components", {}).get("schemas", {}))
    print(f"wrote {OUT} ({n_paths} paths, {n_schemas} schemas)")


if __name__ == "__main__":
    main()
