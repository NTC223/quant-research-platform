"""Dịch alpha viết bằng tên field nền tảng sang tên field WorldQuant BRAIN.

Chỉ đổi tên field, toán tử giữ nguyên. Dựa trên configs/wq/wq_mapping.yaml:
  identical          đổi tên, im lặng
  approx/unverified  đổi tên, in cảnh báo kèm ghi chú khác biệt
  none (hoặc không có wq_id)  không dịch được: giữ nguyên tên, báo lỗi, exit code 1

    PYTHONPATH=packages python scripts/dev/wq_translate.py "rank(ts_delta(total_assets, 5))"
    PYTHONPATH=packages python scripts/dev/wq_translate.py -f alphas.txt   # mỗi dòng một alpha
    echo "rank(cfo)" | PYTHONPATH=packages python scripts/dev/wq_translate.py
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from alpha_dsl.tokenizer import TokenType, Tokenizer

ROOT = Path(__file__).resolve().parents[2]
MAPPING_PATH = ROOT / "configs" / "wq" / "wq_mapping.yaml"

HINTS = {
    "free_cash_flow": "tự tính trên WQ: cashflow_op + capex (kiểm dấu capex trước, xem cảnh báo capex)",
    "market_cap": "dùng cap (đơn vị triệu USD) rồi nhân 1e6 nếu cần",
    "dollar_volume": "volume * close",
    "log_return": "log(1 + returns)",
    "prev_close": "ts_delay(close, 1)",
    "gap_pct": "(open - ts_delay(close, 1)) / ts_delay(close, 1)",
    "amplitude": "(high - low) / ts_delay(close, 1)",
}


@dataclass
class Note:
    name: str
    status: str
    text: str
    hint: str = ""


@dataclass
class Result:
    text: str
    warnings: list[Note] = field(default_factory=list)
    blocked: list[Note] = field(default_factory=list)


def load_mapping(path: Path = MAPPING_PATH) -> dict[str, dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {m["name"]: m for m in doc.get("mappings", [])}


def _offset_of(source: str, line: int, column: int) -> int:
    starts = [0]
    for i, ch in enumerate(source):
        if ch == "\n":
            starts.append(i + 1)
    return starts[line - 1] + column - 1


def _short(note: str, limit: int = 220) -> str:
    note = " ".join(note.split())
    return note if len(note) <= limit else note[: limit - 1] + "…"


def translate(source: str, mapping: dict[str, dict]) -> Result:
    tokens = Tokenizer(source).tokenize()
    depth = 0
    assigned: set[str] = set()
    for i, t in enumerate(tokens):
        if t.type == TokenType.LPAREN:
            depth += 1
        elif t.type == TokenType.RPAREN:
            depth -= 1
        elif t.type == TokenType.IDENT and depth == 0 and tokens[i + 1].type == TokenType.ASSIGN:
            assigned.add(t.value)

    edits: list[tuple[int, int, str]] = []
    result = Result(text=source)
    seen: set[str] = set()
    depth = 0
    for i, t in enumerate(tokens):
        if t.type == TokenType.LPAREN:
            depth += 1
            continue
        if t.type == TokenType.RPAREN:
            depth -= 1
            continue
        if t.type != TokenType.IDENT:
            continue
        nxt = tokens[i + 1].type
        if nxt == TokenType.LPAREN or nxt == TokenType.ASSIGN or t.value in assigned:
            continue
        entry = mapping.get(t.value)
        if entry is None:
            continue
        name, status, wq_id = t.value, entry["status"], entry.get("wq_id")
        if status == "none" or not wq_id:
            if name not in seen:
                seen.add(name)
                result.blocked.append(Note(name, status, _short(entry.get("note", "")), HINTS.get(name, "")))
            continue
        if wq_id != name:
            start = _offset_of(source, t.span.line, t.span.column)
            edits.append((start, start + len(name), wq_id))
        if status in ("approx", "unverified") and name not in seen:
            seen.add(name)
            result.warnings.append(Note(name, status, _short(entry.get("note", ""))))
    out = source
    for start, end, new in sorted(edits, reverse=True):
        out = out[:start] + new + out[end:]
    result.text = out
    return result


def _report(src: str, r: Result, mapping: dict[str, dict]) -> None:
    print(r.text, flush=True)
    for b in r.blocked:
        extra = f" Gợi ý: {b.hint}." if b.hint else ""
        print(f"  [KHÔNG DỊCH ĐƯỢC] {b.name}: không có field tương ứng trên WQ.{extra}", file=sys.stderr)
    for w in r.warnings:
        wid = mapping[w.name]["wq_id"]
        print(f"  [{w.status}] {w.name} -> {wid}: {w.text}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("expression", nargs="?", help="alpha cần dịch (bỏ trống thì đọc stdin)")
    ap.add_argument("-f", "--file", help="file mỗi dòng một alpha")
    args = ap.parse_args(argv)
    mapping = load_mapping()
    if args.file:
        sources = [ln for ln in Path(args.file).read_text(encoding="utf-8").splitlines() if ln.strip()]
    elif args.expression:
        sources = [args.expression]
    else:
        sources = [ln for ln in sys.stdin.read().splitlines() if ln.strip()]
    rc = 0
    for src in sources:
        r = translate(src, mapping)
        _report(src, r, mapping)
        rc = 1 if r.blocked else rc
    return rc


if __name__ == "__main__":
    sys.exit(main())
