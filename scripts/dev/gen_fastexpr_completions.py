from __future__ import annotations

import json
import re
from pathlib import Path

from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION, OperatorRegistry
from alpha_dsl.yaml_catalog import load_catalog_dir

TARGET = Path("apps/web/src/components/simulate/fastexpr-completions.ts")
FIELDS_DIR = Path("configs/fields")


def _snippet(spec) -> str:
    names = [a.name for a in spec.args if a.name not in spec.keyword_only]
    body = ", ".join(f"${{{i}:{n}}}" for i, n in enumerate(names, start=1))
    return f"{spec.name}({body})$0"


def _line(spec) -> str:
    return ("  { name: %s, signature: %s, description: %s, snippet: %s },"
            % tuple(json.dumps(v) for v in (spec.name, spec.signature, spec.description, _snippet(spec))))


def _field_line(spec) -> str:
    values = (spec.name, spec.value_type.value.lower(), spec.unit or "", spec.description or "")
    return ("  { name: %s, valueType: %s, unit: %s, description: %s },"
            % tuple(json.dumps(v, ensure_ascii=False) for v in values))


def main() -> None:
    registry = OperatorRegistry()
    rows = "\n".join(_line(registry.resolve(n)) for n in sorted(registry.names()))
    text = TARGET.read_text(encoding="utf-8")
    text = re.sub(r"(export const FASTEXPR_OPERATOR_SPECS: FastExprOperatorSpec\[\] = \[\n).*?(\n\];)",
                  lambda m: m.group(1) + rows + m.group(2), text, count=1, flags=re.S)
    specs = load_catalog_dir(FIELDS_DIR).specs()
    field_rows = "\n".join(_field_line(specs[name]) for name in sorted(specs))
    text, replaced = re.subn(
        r"(export const FASTEXPR_FIELD_SPECS: FastExprFieldSpec\[\] = \[\n).*?(\n\];)",
        lambda m: m.group(1) + field_rows + m.group(2), text, count=1, flags=re.S)
    if replaced != 1:
        raise SystemExit("không tìm thấy khối FASTEXPR_FIELD_SPECS trong " + str(TARGET))
    text = re.sub(r"quy mô \d+ operator \+ \d+ field",
                  f"quy mô {len(registry.names())} operator + {len(specs)} field", text)
    text = re.sub(r"version [0-9.]+ lúc sinh file này", f"version {OPERATOR_REGISTRY_VERSION} lúc sinh file này", text)
    text = text.replace("(xem lịch sử git của file này)", "(scripts/dev/gen_fastexpr_completions.py)")
    TARGET.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
