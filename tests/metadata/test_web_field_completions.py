import re
from pathlib import Path

from alpha_dsl.yaml_catalog import load_catalog_dir

ROOT = Path(__file__).resolve().parents[2]
TS = ROOT / "apps/web/src/components/simulate/fastexpr-completions.ts"


def _web_fields() -> list[tuple[str, str]]:
    text = TS.read_text(encoding="utf-8")
    block = text[text.index("export const FASTEXPR_FIELD_SPECS"):]
    block = block[: block.index("\n];")]
    return re.findall(r'^\s+\{ name: "([a-z_0-9]+)", valueType: "([a-z_]+)"', block, flags=re.M)


def test_web_suggests_exactly_the_catalog_fields() -> None:
    specs = load_catalog_dir(ROOT / "configs" / "fields").specs()
    web = _web_fields()
    assert [name for name, _ in web] == sorted(specs)


def test_web_value_types_match_the_catalog() -> None:
    specs = load_catalog_dir(ROOT / "configs" / "fields").specs()
    for name, value_type in _web_fields():
        if name in specs:
            assert value_type == specs[name].value_type.value.lower(), name
