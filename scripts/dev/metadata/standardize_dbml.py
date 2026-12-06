from __future__ import annotations

import argparse
import datetime
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "analytics" / "dbt" / "models" / "standardize"
AREA_CODES = {
    "accounting": "ac", "arrangement": "ar", "business_direction": "bd", "common": "cm",
    "documentation": "do", "event": "ev", "group": "gr", "involved_party": "ip",
    "location": "lo", "product": "pd", "property": "pr", "transaction": "tx",
}
_REF = re.compile(r"ref\('([a-z_0-9]+)'\)")


@dataclass(frozen=True)
class ModelDoc:
    area: str
    name: str
    primary_key: tuple[str, ...]
    unique_columns: tuple[str, ...]
    references: tuple[tuple[str, str, str], ...]


def parse_describe(text: str) -> list[tuple[str, str]]:
    columns: list[tuple[str, str]] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            if columns:
                break
            continue
        parts = line.split("\t")
        if len(parts) < 2 or parts[0].endswith("col_name"):
            continue
        data_type = "varchar" if parts[1] == "string" else parts[1]
        columns.append((parts[0], data_type))
    return columns


def _test_names(column: dict) -> list[str]:
    return [t if isinstance(t, str) else next(iter(t)) for t in column.get("data_tests") or []]


def load_models(models_dir: Path) -> list[ModelDoc]:
    models: list[ModelDoc] = []
    for schema_path in sorted(models_dir.glob("*/schema.yml")):
        doc = yaml.safe_load(schema_path.read_text(encoding="utf-8")) or {}
        for model in doc.get("models") or []:
            columns = model.get("columns") or []
            combination: tuple[str, ...] = ()
            for test in model.get("data_tests") or []:
                if isinstance(test, dict) and "dbt_utils.unique_combination_of_columns" in test:
                    combination = tuple(test["dbt_utils.unique_combination_of_columns"]["combination_of_columns"])
            unique = [c["name"] for c in columns if "unique" in _test_names(c)]
            keyed = [c["name"] for c in columns if {"unique", "not_null"} <= set(_test_names(c))]
            primary_key = combination or tuple(keyed[:1])
            references = []
            for column in columns:
                for test in column.get("data_tests") or []:
                    if isinstance(test, dict) and "relationships" in test:
                        target = _REF.fullmatch(test["relationships"]["to"].strip())
                        if target is None:
                            raise ValueError(f"{model['name']}.{column['name']}: relationships.to không phải ref()")
                        references.append((column["name"], target.group(1), test["relationships"]["field"]))
            models.append(
                ModelDoc(
                    area=schema_path.parent.name,
                    name=model["name"],
                    primary_key=primary_key,
                    unique_columns=tuple(name for name in unique if name not in primary_key),
                    references=tuple(references),
                )
            )
    return models


def render(models: list[ModelDoc], columns: dict[str, list[tuple[str, str]]], generated_on: str) -> str:
    missing = sorted(m.name for m in models if not columns.get(m.name))
    if missing:
        raise ValueError(f"không có cột vật lý cho: {missing} (model chưa build?)")
    area_of = {m.name: m.area for m in models}
    areas = sorted({m.area for m in models})
    lines = [
        f"// ERD — analytics/dbt/models/standardize/ ({len(models)} models / {len(areas)} areas)",
        f"// Regenerated {generated_on} bằng scripts/dev/metadata/standardize_dbml.py — KHÔNG sửa tay.",
        "// - Cột/kiểu: `describe` trên Spark, đúng vật lý Iceberg đang chạy (string in thành varchar).",
        "// - PK: test unique_combination_of_columns / unique trong schema.yml — mọi bảng có phiên bản",
        "//   đều gồm known_from trong khoá.",
        "// - Ref: test relationships trong schema.yml, khớp 1:1.",
        "// - Cảnh báo dbdiagram CHỦ ĐÍCH giữ lại: FK theo business key vào bảng có phiên bản",
        "//   (std_ar_listing, std_ip_legal_entity: PK thật gồm cả valid_from / known_from), và FK",
        "//   trên cột nullable — ép NOT NULL sẽ nói dối vật lý.",
        "// Paste vào https://dbdiagram.io — Table schema = area folder để group/color.",
    ]
    for area in areas:
        lines += ["", f"// ============================== {area} ({AREA_CODES.get(area, area)}) =============================="]
        for model in sorted((m for m in models if m.area == area), key=lambda m: m.name):
            physical = columns[model.name]
            names = {name for name, _ in physical}
            absent = [name for name in model.primary_key if name not in names]
            if absent:
                raise ValueError(f"{model.name}: khoá của schema.yml không có trong bảng: {absent}")
            single_key = model.primary_key[0] if len(model.primary_key) == 1 else None
            lines.append(f"Table {area}.{model.name} {{")
            for name, data_type in physical:
                suffix = " [pk]" if name == single_key else " [unique]" if name in model.unique_columns else ""
                lines.append(f"  {name} {data_type}{suffix}")
            if len(model.primary_key) > 1:
                lines += ["  indexes {", f"    ({', '.join(model.primary_key)}) [pk]", "  }"]
            lines.append("}")
    refs = sorted(
        f"Ref: {m.area}.{m.name}.{column} > {area_of[target]}.{target}.{field}"
        for m in models
        for column, target, field in m.references
        if target in area_of
    )
    if refs:
        lines += [""] + refs
    return "\n".join(lines) + "\n"


def describe_table(name: str) -> str:
    result = subprocess.run(
        [
            "docker", "exec", "spark-thriftserver", "beeline", "-u", "jdbc:hive2://localhost:10000",
            "--silent=true", "--outputformat=tsv2", "-e", f"describe lakehouse.standardize.{name}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description="Dựng ERD DBML của tầng standardize.")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    models = load_models(MODELS_DIR)
    columns = {model.name: parse_describe(describe_table(model.name)) for model in models}
    text = render(models, columns, generated_on=datetime.date.today().isoformat())
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"{args.out}: {len(models)} bảng, {text.count(chr(10) + 'Ref: ')} cạnh")


if __name__ == "__main__":
    main()
