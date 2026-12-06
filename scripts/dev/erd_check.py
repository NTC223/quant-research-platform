from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]


def normalize_type(t: str) -> str:
    if not t:
        return ""
    t = t.strip()
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
        t = t[1:-1].strip()
    t = t.lower()
    t = re.sub(r"\s+", " ", t)

    m_arr = re.match(r"^(?:array|list)<(.+)>$", t)
    if m_arr:
        inner = m_arr.group(1).strip()
        return f"list<{normalize_type(inner)}>"

    if t.startswith("varchar") or t == "text":
        return "string"
    if t in ("int", "int4", "integer"):
        return "integer"
    if t in ("bigint", "int8", "long"):
        return "long"
    if t in ("timestamp", "timestamptz", "timestamp without time zone", "timestamp with time zone"):
        return "timestamp"
    if t in ("bool", "boolean"):
        return "boolean"
    if t.startswith("decimal") or t.startswith("numeric"):
        m = re.match(r"(?:decimal|numeric)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)", t)
        if m:
            return f"decimal({m.group(1)}, {m.group(2)})"
        return "decimal"
    return t


def parse_dbml(content: str) -> dict[str, dict[str, Any]]:
    tables: dict[str, dict[str, Any]] = {}

    cleaned_lines = []
    for line in content.splitlines():
        line_no_comment = re.sub(r"//.*$", "", line)
        cleaned_lines.append(line_no_comment)
    cleaned_text = "\n".join(cleaned_lines)

    table_pattern = re.compile(
        r"Table\s+([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)?)(?:\s+as\s+[a-zA-Z0-9_]+)?\s*\{",
        re.MULTILINE,
    )

    matches = list(table_pattern.finditer(cleaned_text))
    for i, match in enumerate(matches):
        full_table_name = match.group(1)
        table_name = full_table_name.split(".")[-1]
        start_idx = match.end()
        end_idx = matches[i + 1].start() if i + 1 < len(matches) else len(cleaned_text)
        block = cleaned_text[start_idx:end_idx]

        brace_count = 1
        block_content = ""
        for char_idx, char in enumerate(block):
            if char == "{":
                brace_count += 1
            elif char == "}":
                brace_count -= 1
                if brace_count == 0:
                    block_content = block[:char_idx]
                    break

        columns: dict[str, str] = {}
        pk_cols: list[str] = []
        table_note = ""

        in_indexes = False
        in_note = False
        for raw_line in block_content.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("indexes {") or line == "indexes{":
                in_indexes = True
                continue
            if in_indexes:
                if line == "}":
                    in_indexes = False
                elif "[pk]" in line:
                    m_pk = re.search(r"\(([^)]+)\)\s*\[pk\]", line)
                    if m_pk:
                        for c in m_pk.group(1).split(","):
                            c_name = c.strip()
                            if c_name and c_name not in pk_cols:
                                pk_cols.append(c_name)
                continue

            m_note = re.match(r"^note:\s*(?:'''(.*?)'''|'([^']*)'|\"([^\"]*)\"|(.*))$", line, re.IGNORECASE)
            if m_note:
                table_note = (m_note.group(1) or m_note.group(2) or m_note.group(3) or m_note.group(4) or "").strip()
                continue

            m_col = re.match(
                r"^([a-zA-Z0-9_]+)\s+(?:\"([^\"]+)\"|'([^']+)'|([a-zA-Z0-9_(),\s<>:]+?))(?:\s*\[(.*?)\])?$",
                line,
            )
            if m_col:
                col_name = m_col.group(1)
                col_type = (m_col.group(2) or m_col.group(3) or m_col.group(4) or "").strip()
                col_settings = m_col.group(5) or ""

                columns[col_name] = col_type
                if "pk" in [s.strip().lower() for s in col_settings.split(",")]:
                    if col_name not in pk_cols:
                        pk_cols.append(col_name)

        tables[table_name] = {
            "full_name": full_table_name,
            "columns": columns,
            "pk": pk_cols,
            "note": table_note,
        }

    return tables


def _extract_columns_from_sql(code: str) -> list[str]:
    cleaned = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    cleaned = re.sub(r"--[^\n]*", " ", cleaned)
    m_select = re.findall(
        r"\bselect\s+(.*?)\s+\bfrom\b",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not m_select:
        return []
    select_clause = m_select[-1]
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in select_clause:
        if ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())

    cols: list[str] = []
    for p in parts:
        if not p:
            continue
        m_as = re.search(r"\bas\s+([a-zA-Z0-9_]+)$", p, flags=re.IGNORECASE)
        if m_as:
            cols.append(m_as.group(1).lower())
        else:
            toks = p.split()
            if toks:
                c = toks[-1].split(".")[-1].lower()
                if re.match(r"^[a-zA-Z0-9_]+$", c):
                    cols.append(c)
    return cols


def compare_schemas(
    dbml_tables: dict[str, dict[str, Any]],
    cat_tables: dict[str, dict[str, Any]],
    ignore_tables: set[str] | None = None,
) -> dict[str, Any]:
    ignore_tables = ignore_tables or set()
    dbml_names = set(dbml_tables.keys()) - ignore_tables
    cat_names = set(cat_tables.keys()) - ignore_tables

    missing_tables = sorted(dbml_names - cat_names)
    extra_tables = sorted(cat_names - dbml_names)

    table_diffs: dict[str, dict[str, Any]] = {}

    for tbl in sorted(dbml_names & cat_names):
        dbml_cols = dbml_tables[tbl]["columns"]
        cat_cols = cat_tables[tbl]["columns"]

        dbml_col_names = set(dbml_cols.keys())
        cat_col_names = set(cat_cols.keys())

        missing_cols = sorted(dbml_col_names - cat_col_names)
        extra_cols = sorted(cat_col_names - dbml_col_names)

        type_mismatches = []
        for col in sorted(dbml_col_names & cat_col_names):
            d_type = normalize_type(dbml_cols[col])
            raw_c_type = cat_cols.get(col)
            c_type = normalize_type(raw_c_type) if raw_c_type else None
            if c_type and c_type != "" and d_type != c_type:
                type_mismatches.append((col, dbml_cols[col], raw_c_type))

        if missing_cols or extra_cols or type_mismatches:
            table_diffs[tbl] = {
                "missing_columns": missing_cols,
                "extra_columns": extra_cols,
                "type_mismatches": type_mismatches,
            }

    has_diff = bool(missing_tables or extra_tables or table_diffs)
    return {
        "has_diff": has_diff,
        "missing_tables": missing_tables,
        "extra_tables": extra_tables,
        "table_diffs": table_diffs,
    }


def check_erd_against_catalog(
    dbml_content: str,
    catalog: Any,
    namespace: str,
    ignore_tables: set[str] | None = None,
    group: str | None = None,
) -> dict[str, Any]:
    dbml_tables = parse_dbml(dbml_content)

    if group:
        pfx = f"nhóm: {group}".lower()
        pfx_compact = f"nhóm:{group}".lower()
        dbml_tables = {
            t: data for t, data in dbml_tables.items()
            if data.get("note", "").lower().startswith(pfx) or data.get("note", "").lower().startswith(pfx_compact)
        }

    cat_tables: dict[str, dict[str, Any]] = {}
    table_idents = catalog.list_tables(namespace)
    for ident in table_idents:
        tbl_name = ident[-1] if isinstance(ident, tuple) else str(ident).split(".")[-1]
        if group and tbl_name not in dbml_tables:
            continue
        try:
            ice_table = catalog.load_table(ident)
            cols = {f.name: str(f.field_type) for f in ice_table.schema().fields}
            cat_tables[tbl_name] = {"columns": cols}
        except Exception as e:
            cat_tables[tbl_name] = {"columns": {}, "error": str(e)}

    return compare_schemas(dbml_tables, cat_tables, ignore_tables)


def check_erd_against_manifest(
    dbml_content: str,
    manifest_path: Path | str,
    target_schema: str = "standardize",
    ignore_tables: set[str] | None = None,
    ignore_pending_erd_b: bool = False,
    group: str | None = None,
) -> dict[str, Any]:
    dbml_tables = parse_dbml(dbml_content)

    if group:
        pfx = f"nhóm: {group}".lower()
        pfx_compact = f"nhóm:{group}".lower()
        dbml_tables = {
            t: data for t, data in dbml_tables.items()
            if data.get("note", "").lower().startswith(pfx) or data.get("note", "").lower().startswith(pfx_compact)
        }

    m_path = Path(manifest_path)
    with m_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    cat_tables: dict[str, dict[str, Any]] = {}
    nodes = data.get("nodes", {})
    for node_key, node in nodes.items():
        res_type = node.get("resource_type")
        if res_type not in ("model", "seed"):
            continue
        schema = node.get("schema")
        if schema != target_schema and f"layer::{target_schema}" not in node.get("tags", []):
            continue

        alias = node.get("alias") or node.get("name")
        if "probe" in alias:
            continue
        if group and alias not in dbml_tables:
            continue

        cols: dict[str, str | None] = {}
        for col_name, col_data in node.get("columns", {}).items():
            cols[col_name] = col_data.get("data_type")

        code = node.get("compiled_code", "")
        if code:
            sql_cols = _extract_columns_from_sql(code)
            for c in sql_cols:
                if c not in cols:
                    cols[c] = None

        cat_tables[alias] = {"columns": cols}

    ignored = set(ignore_tables or [])
    if ignore_pending_erd_b:
        pending_dropped = {
            "std_cm_next_trading_day",
            "std_cm_trading_day",
            "std_cm_treasury_rate",
            "std_ev_earnings_announcement",
            "std_ev_benchmark_corporate_action",
            "std_tx_benchmark_price_bar",
            "std_tx_market_cap_observation",
        }
        pending_added = {"std_ip_legal_entity_version"}
        ignored |= pending_dropped | pending_added

    diffs = compare_schemas(dbml_tables, cat_tables, ignore_tables=ignored)

    if ignore_pending_erd_b and diffs["table_diffs"]:
        filtered_diffs: dict[str, dict[str, Any]] = {}
        for tbl, d in diffs["table_diffs"].items():
            m_cols = set(d.get("missing_columns", []))
            e_cols = set(d.get("extra_columns", []))

            e_cols.discard("pit_basis")

            if tbl.startswith("std_ac_"):
                e_cols -= {"cik", "filing_date", "period_end_date", "calendar_date", "reported_currency"}
            if tbl in ("std_do_financial_report_document", "std_pd_share_count_observation"):
                e_cols.discard("cik")
            if tbl in ("std_ar_index_membership", "std_ar_listing"):
                e_cols.discard("is_current")
            if tbl == "std_tx_insider_transaction":
                e_cols.discard("owner_name")
            if tbl == "std_cm_publisher_calendar":
                e_cols.discard("next_business_day")
            if tbl == "std_cm_session_calendar":
                e_cols -= {"next_session", "prev_session"}
            if tbl == "std_ip_legal_entity":
                e_cols -= {
                    "company_name", "country_code", "fama_industry", "industry", "industry_key",
                    "is_current", "known_from", "known_from_basis", "location", "sector",
                    "sector_key", "sic_code", "sic_industry", "sic_sector", "source_run_date",
                    "valid_from", "valid_to", "website"
                }
            if tbl == "std_ac_valuation_metric":
                m_cols.discard("market_cap")
                e_cols.discard("vendor_market_cap")

            types = d.get("type_mismatches", [])
            if m_cols or e_cols or types:
                filtered_diffs[tbl] = {
                    "missing_columns": sorted(m_cols),
                    "extra_columns": sorted(e_cols),
                    "type_mismatches": types,
                }

        diffs["table_diffs"] = filtered_diffs
        diffs["has_diff"] = bool(diffs["missing_tables"] or diffs["extra_tables"] or filtered_diffs)

    return diffs


def check_every_raw_column_modeled(
    repo_root: Path | None = None,
    compiled_dir: Path | None = None,
) -> dict[str, Any]:
    import glob
    import yaml

    root = repo_root or REPO_ROOT
    c_dir = compiled_dir or root / "analytics" / "dbt" / "target" / "compiled" / "alpha_lakehouse_dbt" / "models" / "standardize"
    if not c_dir.exists():
        c_dir = root / "analytics" / "dbt" / "models" / "standardize"

    contracts: dict[str, tuple[str, str, list[tuple[str, str]]]] = {}
    pattern = str(root / "contracts/raw/*/*.schema.yaml")
    for f in glob.glob(pattern):
        with open(f, encoding="utf-8") as h:
            d = yaml.safe_load(h)
        src = d.get("source") or ("alpaca" if "/alpaca/" in f else ("fred" if "/fred/" in f else "sharadar"))
        ep = d.get("source_endpoint")
        table = Path(f).name.replace(".schema.yaml", "")
        cols = [
            (c["name"], str(c.get("source") or c["name"]))
            for c in d.get("columns", [])
            if not str(c.get("source") or "").startswith("@")
        ]
        contracts[table] = (src, ep, cols)

    map_path = root / "contracts" / "vocabulary" / "field_concept_map.yaml"
    not_modeled_set: set[tuple[str, str, str]] = set()
    if map_path.exists():
        with open(map_path, encoding="utf-8") as h:
            map_data = yaml.safe_load(h)
        for entry in map_data.get("mappings", []):
            if entry.get("not_modeled"):
                src = entry.get("source")
                ep = entry.get("endpoint")
                fld = entry.get("field")
                not_modeled_set.add((src, ep, fld))

    read_columns: set[tuple[str, str, str]] = set()
    sql_files = list(c_dir.rglob("*.sql"))
    for p in sql_files:
        if "probe" in p.name:
            continue
        sql = p.read_text(encoding="utf-8")
        sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
        sql = re.sub(r"--[^\n]*", " ", sql).lower()
        tokens = set(re.findall(r"[a-z_][a-z0-9_]*", sql))

        used_tables = [t for t in contracts if re.search(rf"\b{t}\b", sql)]
        for t in used_tables:
            src, ep, cols = contracts[t]
            for name, source in cols:
                if name.lower() in tokens or source.lower() in tokens:
                    read_columns.add((src, ep, source))

    all_raw_cols: set[tuple[str, str, str]] = set()
    for t, (src, ep, cols) in contracts.items():
        for name, source in cols:
            all_raw_cols.add((src, ep, source))

    unmodeled = sorted(all_raw_cols - read_columns - not_modeled_set)

    return {
        "total_raw_columns": len(all_raw_cols),
        "modeled_columns": read_columns,
        "not_modeled_columns": not_modeled_set,
        "unmodeled_columns": unmodeled,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Kiểm tra ERD DBML so với PyIceberg catalog hoặc dbt manifest"
    )
    parser.add_argument("--dbml", required=True, type=Path, help="Đường dẫn file DBML")
    parser.add_argument("--namespace", default="standardize", help="Namespace trong catalog")
    parser.add_argument("--catalog", default="default", help="Tên catalog PyIceberg (mặc định: default)")
    parser.add_argument(
        "--compiled",
        action="store_true",
        help="Đọc manifest.json thay cho catalog",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=REPO_ROOT / "analytics/dbt/target/manifest.json",
        help="Đường dẫn manifest.json (khi dùng --compiled)",
    )
    parser.add_argument(
        "--ignore-pending",
        action="store_true",
        help="Bỏ qua các khác biệt đã biết từ các task Plan B đang chạy song song",
    )
    parser.add_argument(
        "--group",
        help="Chỉ so các bảng DBML có Note bắt đầu bằng 'nhóm: <group>' (ví dụ: bi), bỏ qua bảng target ngoài tập đó",
    )
    args = parser.parse_args()

    dbml_path = args.dbml
    if not dbml_path.exists():
        print(f"Error: DBML file not found: {dbml_path}", file=sys.stderr)
        return 1

    content = dbml_path.read_text(encoding="utf-8")

    if args.compiled:
        manifest_path = args.manifest
        if not manifest_path.exists():
            print(f"Error: manifest.json not found: {manifest_path}", file=sys.stderr)
            return 1
        diffs = check_erd_against_manifest(
            content,
            manifest_path=manifest_path,
            target_schema=args.namespace,
            ignore_pending_erd_b=args.ignore_pending,
            group=args.group,
        )
    else:
        from pyiceberg.catalog import load_catalog
        cat = load_catalog(args.catalog)
        diffs = check_erd_against_catalog(
            content,
            catalog=cat,
            namespace=args.namespace,
            group=args.group,
        )

    if not diffs["has_diff"]:
        print(f"OK: ERD {dbml_path.name} khớp hoàn toàn với target.")
        return 0

    print(f"MISMATCH: ERD {dbml_path.name} có lệch so với target:")
    if diffs["missing_tables"]:
        print(f"  Missing tables in target ({len(diffs['missing_tables'])}):")
        for t in diffs["missing_tables"]:
            print(f"    - {t}")
    if diffs["extra_tables"]:
        print(f"  Extra tables in target ({len(diffs['extra_tables'])}):")
        for t in diffs["extra_tables"]:
            print(f"    - {t}")
    if diffs["table_diffs"]:
        print(f"  Table column / type mismatches ({len(diffs['table_diffs'])}):")
        for t, d in diffs["table_diffs"].items():
            print(f"    Table {t}:")
            if d.get("missing_columns"):
                print(f"      Missing columns: {', '.join(d['missing_columns'])}")
            if d.get("extra_columns"):
                print(f"      Extra columns: {', '.join(d['extra_columns'])}")
            if d.get("type_mismatches"):
                for col, dt, ct in d["type_mismatches"]:
                    print(f"      Type mismatch: {col} (DBML={dt} vs target={ct})")

    return 1


if __name__ == "__main__":
    sys.exit(main())
