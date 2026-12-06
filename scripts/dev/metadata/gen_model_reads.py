from __future__ import annotations

import argparse
import glob
import pathlib
import re
import sys
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DEFAULT_OUT = REPO_ROOT / "tests" / "metadata" / "fixtures" / "model_reads.tsv"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Đo model standardize nào đọc cột raw nào từ SQL compiled"
    )
    parser.add_argument(
        "--compiled-dir",
        type=pathlib.Path,
        required=True,
        help="Đường dẫn thư mục chứa SQL đã compile (chứa các file std_*.sql)",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=DEFAULT_OUT,
        help=f"Đường dẫn file TSV đầu ra (mặc định: {DEFAULT_OUT})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    compiled_dir: pathlib.Path = args.compiled_dir
    out_path: pathlib.Path = args.out

    contracts = {}
    pattern_sharadar = str(REPO_ROOT / "contracts/raw/sharadar/*.schema.yaml")
    pattern_fred = str(REPO_ROOT / "contracts/raw/fred/*.schema.yaml")
    for f in glob.glob(pattern_sharadar) + glob.glob(pattern_fred):
        with open(f, encoding="utf-8") as handle:
            d = yaml.safe_load(handle)
        src = "fred" if "/fred/" in f else "sharadar"
        table = pathlib.Path(f).name.replace(".schema.yaml", "")
        cols = [
            (c["name"], c["source"])
            for c in d["columns"]
            if c.get("source") and not str(c["source"]).startswith("@")
        ]
        contracts[table] = (src, d["source_endpoint"], cols)

    rows = []
    tables_of = {}

    compiled_files = sorted(compiled_dir.rglob("std_*.sql"))
    for p in compiled_files:
        sql = p.read_text(encoding="utf-8")
        sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
        sql = re.sub(r"--[^\n]*", " ", sql).lower()
        model = p.stem
        used = sorted({t for t in contracts if re.search(rf"\b{t}\b", sql)})
        std_refs = sorted(set(re.findall(r"\b(std_[a-z0-9_]+)\b", sql)) - {model})
        tables_of[model] = (used, std_refs)
        tokens = set(re.findall(r"[a-z_][a-z0-9_]*", sql))
        for t in used:
            src, ep, cols = contracts[t]
            for name, source in cols:
                if name.lower() in tokens:
                    rows.append((model, src, ep, name, source))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as h:
        h.write("model\tsource\tendpoint\traw_name\tfield\n")
        for r in rows:
            h.write("\t".join(r) + "\n")

    for m, (used, refs) in tables_of.items():
        n = sum(1 for r in rows if r[0] == m)
        print(f"{m:45s} raw={','.join(u.replace('raw_','') for u in used) or '-':45s} cols={n:3d} std_refs={len(refs)}")


if __name__ == "__main__":
    main()
