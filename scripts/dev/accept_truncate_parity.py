#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
_PACKAGES_DIR = REPO_ROOT / "packages"
_WORKER_DIR = REPO_ROOT / "apps" / "worker"
_SCRIPT_DIR = Path(__file__).resolve().parent

sys.path = [p for p in sys.path if (Path(p).resolve() if p else Path.cwd().resolve()) != _SCRIPT_DIR]
sys.path = [
    p for p in sys.path
    if (Path(p).resolve() if p else Path.cwd().resolve()) not in (_PACKAGES_DIR.resolve(), _WORKER_DIR.resolve())
]
sys.path.insert(0, str(_WORKER_DIR))
sys.path.insert(0, str(_PACKAGES_DIR))

from engine_parity.alphas import AlphaSpec, load_alphas
from engine_parity.compare import compare_alpha
from engine_parity.results import AlphaResult, read_result

R21_06_MIN_CORR = 0.98
R21_05_MIN_CORR = 0.99
R21_05_MAX_WEIGHT_CENTER = 0.50
R21_05_MAX_WEIGHT_TOL = 0.01
R21_08_MIN_CORR = 0.998
R21_08_MAX_WEIGHT_CENTER = 0.225
R21_08_MAX_WEIGHT_TOL = 0.01
R21_01_MIN_CORR = 0.94
R21_02_MIN_CORR = 0.92
R21_04_MIN_CORR = 0.96
R21_04_MAX_SHARPE = 1.05
R16_17_MIN_CORR = 0.839
MAX_CORR_DROP = 0.02
MAX_DAILY_PNL_DIFF_USD = 1.0


@dataclass
class AlphaData:
    spec: AlphaSpec
    brain: AlphaResult | None = None
    ours_before: AlphaResult | None = None
    ours_after: AlphaResult | None = None
    before_weights: Any = None
    after_weights: Any = None


@dataclass
class CheckRow:
    id: str
    value: str
    threshold: str
    status: str
    explanation: str = ""


def compute_max_weight(weights: Any, book_size: float = 20_000_000.0) -> float | None:
    if weights is None:
        return None
    if hasattr(weights, "is_empty") and weights.is_empty():
        return None
    if hasattr(weights, "columns") and "w" in weights.columns:
        if book_size <= 0:
            return None
        max_val = weights["w"].abs().max()
        if max_val is None:
            return None
        max_abs_w = float(max_val)
        return max_abs_w / float(book_size)
    return None


def references_industry_field(expression: str) -> bool:
    if not expression:
        return False
    try:
        from alpha_dsl.parser import parse
        from alpha_dsl.ast import Assignment, BinaryOp, Call, Identifier, Program, TernaryOp, UnaryOp

        def _has_industry_ident(node: Any) -> bool:
            if isinstance(node, Identifier):
                return node.name.lower() == "industry"
            if isinstance(node, Program):
                return any(_has_industry_ident(a) for a in node.assignments) or (
                    _has_industry_ident(node.final_expr) if node.final_expr else False
                )
            if isinstance(node, Assignment):
                return _has_industry_ident(node.expr)
            if isinstance(node, Call):
                return any(_has_industry_ident(arg) for arg in node.args) or any(
                    _has_industry_ident(v) for v in node.kwargs.values()
                )
            if isinstance(node, BinaryOp):
                return _has_industry_ident(node.left) or _has_industry_ident(node.right)
            if isinstance(node, UnaryOp):
                return _has_industry_ident(node.operand)
            if isinstance(node, TernaryOp):
                return (
                    _has_industry_ident(node.condition)
                    or _has_industry_ident(node.true_expr)
                    or _has_industry_ident(node.false_expr)
                )
            return False

        prog = parse(expression)
        return _has_industry_ident(prog)
    except Exception:
        import re
        return bool(re.search(r"\bindustry\b", expression, re.IGNORECASE))


def is_untouched_non_industry(
    spec: AlphaSpec,
    before_weights: Any,
) -> bool:
    settings = spec.settings or {}
    neutralization = str(settings.get("neutralization", "market")).lower()
    if neutralization == "industry":
        return False
    if references_industry_field(spec.expression):
        return False
    truncation = float(settings.get("truncation", 0.08))
    book_size = float(settings.get("book_size", 20_000_000.0))
    if truncation <= 0:
        return True
    if before_weights is None or (hasattr(before_weights, "is_empty") and before_weights.is_empty()):
        return False
    if not (hasattr(before_weights, "columns") and "w" in before_weights.columns):
        return False
    limit = truncation * book_size
    max_val = before_weights["w"].abs().max()
    if max_val is None:
        return False
    max_abs_w = float(max_val)
    return max_abs_w < (limit - 1e-5)


def check_pnl_match(
    daily_before: list[tuple[str, float]],
    daily_after: list[tuple[str, float]],
    max_allowed_diff: float = MAX_DAILY_PNL_DIFF_USD,
) -> tuple[bool, float]:
    if not daily_before or not daily_after:
        return False, float("inf")
    dict_before = dict(daily_before)
    dict_after = dict(daily_after)
    if set(dict_before.keys()) != set(dict_after.keys()):
        return False, float("inf")
    max_diff = 0.0
    for d, val_b in dict_before.items():
        val_a = dict_after[d]
        diff = abs(val_a - val_b)
        if diff > max_diff:
            max_diff = diff
    return (max_diff < max_allowed_diff), max_diff


def evaluate_truncate_parity(
    eval_data: dict[str, AlphaData],
    all_specs: list[AlphaSpec] | None = None,
) -> list[CheckRow]:
    rows: list[CheckRow] = []

    data_06 = eval_data.get("R21-06")
    if data_06 is None or data_06.ours_after is None or data_06.brain is None:
        rows.append(CheckRow(
            id="HAR 60 close (R21-06)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_06_MIN_CORR}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_06.ours_after, data_06.brain).get("daily_corr")
        passed = (corr is not None and corr >= R21_06_MIN_CORR)
        rows.append(CheckRow(
            id="HAR 60 close (R21-06)",
            value=f"corr = {corr:.4f}" if corr is not None else "corr = None",
            threshold=f"corr ≥ {R21_06_MIN_CORR}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_05 = eval_data.get("R21-05")
    if data_05 is None or data_05.ours_after is None or data_05.brain is None:
        rows.append(CheckRow(
            id="HAR 59 (R21-05)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_05_MIN_CORR}, max_w {R21_05_MAX_WEIGHT_CENTER} ± {R21_05_MAX_WEIGHT_TOL}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_05.ours_after, data_05.brain).get("daily_corr")
        book = data_05.spec.settings.get("book_size", 20_000_000.0)
        max_w = compute_max_weight(data_05.after_weights, book)
        pass_corr = (corr is not None and corr >= R21_05_MIN_CORR)
        pass_w = (max_w is not None and abs(max_w - R21_05_MAX_WEIGHT_CENTER) <= R21_05_MAX_WEIGHT_TOL)
        passed = pass_corr and pass_w
        corr_str = f"corr = {corr:.4f}" if corr is not None else "corr = None"
        w_str = f"max_w = {max_w:.4f}" if max_w is not None else "max_w = thiếu"
        rows.append(CheckRow(
            id="HAR 59 (R21-05)",
            value=f"{corr_str}, {w_str}",
            threshold=f"corr ≥ {R21_05_MIN_CORR}, max_w {R21_05_MAX_WEIGHT_CENTER} ± {R21_05_MAX_WEIGHT_TOL}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_08 = eval_data.get("R21-08")
    if data_08 is None or data_08.ours_after is None or data_08.brain is None:
        rows.append(CheckRow(
            id="HAR 62 (R21-08)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_08_MIN_CORR}, max_w {R21_08_MAX_WEIGHT_CENTER} ± {R21_08_MAX_WEIGHT_TOL}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_08.ours_after, data_08.brain).get("daily_corr")
        book = data_08.spec.settings.get("book_size", 20_000_000.0)
        max_w = compute_max_weight(data_08.after_weights, book)
        pass_corr = (corr is not None and corr >= R21_08_MIN_CORR)
        pass_w = (max_w is not None and abs(max_w - R21_08_MAX_WEIGHT_CENTER) <= R21_08_MAX_WEIGHT_TOL)
        passed = pass_corr and pass_w
        corr_str = f"corr = {corr:.4f}" if corr is not None else "corr = None"
        w_str = f"max_w = {max_w:.4f}" if max_w is not None else "max_w = thiếu"
        rows.append(CheckRow(
            id="HAR 62 (R21-08)",
            value=f"{corr_str}, {w_str}",
            threshold=f"corr ≥ {R21_08_MIN_CORR}, max_w {R21_08_MAX_WEIGHT_CENTER} ± {R21_08_MAX_WEIGHT_TOL}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_01 = eval_data.get("R21-01")
    if data_01 is None or data_01.ours_after is None or data_01.brain is None:
        rows.append(CheckRow(
            id="A (R21-01)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_01_MIN_CORR}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_01.ours_after, data_01.brain).get("daily_corr")
        passed = (corr is not None and corr >= R21_01_MIN_CORR)
        rows.append(CheckRow(
            id="A (R21-01)",
            value=f"corr = {corr:.4f}" if corr is not None else "corr = None",
            threshold=f"corr ≥ {R21_01_MIN_CORR}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_02 = eval_data.get("R21-02")
    if data_02 is None or data_02.ours_after is None or data_02.brain is None:
        rows.append(CheckRow(
            id="B (R21-02)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_02_MIN_CORR}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_02.ours_after, data_02.brain).get("daily_corr")
        passed = (corr is not None and corr >= R21_02_MIN_CORR)
        rows.append(CheckRow(
            id="B (R21-02)",
            value=f"corr = {corr:.4f}" if corr is not None else "corr = None",
            threshold=f"corr ≥ {R21_02_MIN_CORR}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_04 = eval_data.get("R21-04")
    if data_04 is None or data_04.ours_after is None or data_04.brain is None:
        rows.append(CheckRow(
            id="D (R21-04)",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R21_04_MIN_CORR}, Sharpe ≤ {R21_04_MAX_SHARPE}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_04.ours_after, data_04.brain).get("daily_corr")
        sharpe = data_04.ours_after.summary.get("sharpe")
        pass_corr = (corr is not None and corr >= R21_04_MIN_CORR)
        pass_sharpe = (sharpe is not None and sharpe <= R21_04_MAX_SHARPE)
        passed = pass_corr and pass_sharpe
        corr_str = f"corr = {corr:.4f}" if corr is not None else "corr = None"
        sharpe_str = f"Sharpe = {sharpe:.4f}" if sharpe is not None else "Sharpe = None"
        rows.append(CheckRow(
            id="D (R21-04)",
            value=f"{corr_str}, {sharpe_str}",
            threshold=f"corr ≥ {R21_04_MIN_CORR}, Sharpe ≤ {R21_04_MAX_SHARPE}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    data_1617 = eval_data.get("R16-17")
    if data_1617 is None or data_1617.ours_after is None or data_1617.brain is None:
        rows.append(CheckRow(
            id="R16-17",
            value="thiếu kết quả",
            threshold=f"corr ≥ {R16_17_MIN_CORR}",
            status="TRƯỢT",
        ))
    else:
        corr = compare_alpha(data_1617.ours_after, data_1617.brain).get("daily_corr")
        passed = (corr is not None and corr >= R16_17_MIN_CORR)
        rows.append(CheckRow(
            id="R16-17",
            value=f"corr = {corr:.4f}" if corr is not None else "corr = None",
            threshold=f"corr ≥ {R16_17_MIN_CORR}",
            status="ĐẠT" if passed else "TRƯỢT",
        ))

    special_ids = {"R21-01", "R21-02", "R21-03", "R21-04", "R21-05", "R21-06", "R21-07", "R21-08", "R16-17"}
    dropped_alphas: list[tuple[str, float, float, float]] = []
    missing_other_alphas: list[str] = []
    checked_other_count = 0
    max_drop_seen = 0.0

    for aid, adata in eval_data.items():
        if aid in special_ids:
            continue
        if adata.brain is None:
            continue
        if adata.ours_before is None or adata.ours_after is None:
            missing_other_alphas.append(aid)
            continue
        checked_other_count += 1
        comp_b = compare_alpha(adata.ours_before, adata.brain)
        comp_a = compare_alpha(adata.ours_after, adata.brain)
        cb = comp_b.get("daily_corr")
        ca = comp_a.get("daily_corr")
        if cb is not None and ca is not None:
            drop = cb - ca
            if drop > max_drop_seen:
                max_drop_seen = drop
            if drop > MAX_CORR_DROP:
                dropped_alphas.append((aid, cb, ca, drop))

    has_other_failure = bool(dropped_alphas or missing_other_alphas or checked_other_count == 0)
    explanation_parts = []
    if dropped_alphas:
        explanation_parts.append(
            "Danh sách alpha giảm corr > 0.02:\n"
            + "\n".join(f"  - {aid}: before={cb:.4f}, after={ca:.4f}, giảm={d:.4f}" for aid, cb, ca, d in dropped_alphas)
        )
    if missing_other_alphas:
        explanation_parts.append(f"Thiếu kết quả before/after: {', '.join(missing_other_alphas)}")
    if checked_other_count == 0 and not missing_other_alphas:
        explanation_parts.append("Không có alpha đối chứng nào được kiểm tra (yêu cầu ít nhất 1 alpha)")

    val_8 = f"max_drop = {max_drop_seen:.4f} ({len(dropped_alphas)} vi phạm)"
    if missing_other_alphas:
        val_8 += f", {len(missing_other_alphas)} thiếu"
    if checked_other_count == 0:
        val_8 = "0 alpha đối chứng"

    rows.append(CheckRow(
        id="alphas.yaml (corr drop)",
        value=val_8,
        threshold=f"corr giảm ≤ {MAX_CORR_DROP}",
        status="TRƯỢT" if has_other_failure else "ĐẠT",
        explanation="\n".join(explanation_parts),
    ))

    untouched_failures: list[tuple[str, float]] = []
    missing_untouched: list[str] = []
    checked_untouched_count = 0
    max_pnl_diff_seen = 0.0

    for aid, adata in eval_data.items():
        if not is_untouched_non_industry(adata.spec, adata.before_weights):
            continue
        if adata.ours_before is None or adata.ours_after is None:
            if adata.brain is not None:
                missing_untouched.append(aid)
            continue
        checked_untouched_count += 1
        matched, max_diff = check_pnl_match(
            adata.ours_before.daily, adata.ours_after.daily, MAX_DAILY_PNL_DIFF_USD
        )
        if max_diff != float("inf") and max_diff > max_pnl_diff_seen:
            max_pnl_diff_seen = max_diff
        if not matched:
            untouched_failures.append((aid, max_diff))

    has_untouched_failure = bool(untouched_failures or missing_untouched or checked_untouched_count == 0)
    untouched_explanations = []
    if untouched_failures:
        untouched_explanations.append(
            "Danh sách alpha không chạm trượt PnL (< 1 USD):\n"
            + "\n".join(f"  - {aid}: max_diff = {diff:.4f} USD" for aid, diff in untouched_failures)
        )
    if missing_untouched:
        untouched_explanations.append(f"Thiếu kết quả before/after: {', '.join(missing_untouched)}")
    if checked_untouched_count == 0 and not missing_untouched:
        untouched_explanations.append("Không có alpha không chạm nào được kiểm tra (yêu cầu ít nhất 1 alpha)")

    val_9 = f"max_diff = {max_pnl_diff_seen:.4f} USD ({len(untouched_failures)} vi phạm)"
    if missing_untouched:
        val_9 += f", {len(missing_untouched)} thiếu"
    if checked_untouched_count == 0:
        val_9 = "0 alpha đối chứng"

    rows.append(CheckRow(
        id="untouched non-industry (PnL)",
        value=val_9,
        threshold=f"sai lệch < {MAX_DAILY_PNL_DIFF_USD} USD/ngày",
        status="TRƯỢT" if has_untouched_failure else "ĐẠT",
        explanation="\n".join(untouched_explanations),
    ))

    return rows


def load_eval_data(
    results_dir: Path,
    before_label: str,
    after_label: str,
    alphas_path: Path | None = None,
) -> dict[str, AlphaData]:
    import polars as pl

    alphas_file = alphas_path or (REPO_ROOT / "docs" / "engine-parity" / "alphas.yaml")
    all_specs = load_alphas(alphas_file)
    specs_by_id = {s.id: s for s in all_specs}

    results_path = results_dir.resolve()
    if results_path.name == "round-21":
        round_21_dir = results_path
        runs_root = results_path.parent
    else:
        runs_root = results_path
        round_21_dir = runs_root / "round-21"
    round_16_dir = runs_root / "round-16"

    eval_data: dict[str, AlphaData] = {}

    for spec in all_specs:
        if spec.round == 21:
            r_dir = round_21_dir
        elif spec.id == "R16-17":
            r_dir = round_16_dir
        else:
            r_dir = runs_root / f"round-{spec.round}"

        brain_dir = r_dir / "brain" / spec.id
        before_dir = r_dir / before_label / "ours" / spec.id
        after_dir = r_dir / after_label / "ours" / spec.id

        is_mandatory = (spec.round == 21 or spec.id == "R16-17")
        has_any_data = brain_dir.exists() or before_dir.exists() or after_dir.exists()

        if not (is_mandatory or has_any_data):
            continue

        brain_res: AlphaResult | None = None
        if brain_dir.exists():
            try:
                res = read_result(r_dir, "brain", spec.id)
                if res.daily or res.summary:
                    brain_res = res
            except Exception:
                brain_res = None

        before_res: AlphaResult | None = None
        before_weights: Any = None
        if before_dir.exists():
            try:
                res = read_result(r_dir / before_label, "ours", spec.id)
                if res.daily or res.summary:
                    before_res = res
            except Exception:
                before_res = None
            bw_path = before_dir / "weights.parquet"
            if bw_path.is_file():
                try:
                    before_weights = pl.read_parquet(bw_path)
                except Exception:
                    before_weights = None

        after_res: AlphaResult | None = None
        after_weights: Any = None
        if after_dir.exists():
            try:
                res = read_result(r_dir / after_label, "ours", spec.id)
                if res.daily or res.summary:
                    after_res = res
            except Exception:
                after_res = None
            aw_path = after_dir / "weights.parquet"
            if aw_path.is_file():
                try:
                    after_weights = pl.read_parquet(aw_path)
                except Exception:
                    after_weights = None

        eval_data[spec.id] = AlphaData(
            spec=spec,
            brain=brain_res,
            ours_before=before_res,
            ours_after=after_res,
            before_weights=before_weights,
            after_weights=after_weights,
        )

    return eval_data


def format_table(rows: list[CheckRow]) -> str:
    lines = [
        "| id | Giá trị | Ngưỡng | Kết luận |",
        "|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r.id} | {r.value} | {r.threshold} | {r.status} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Nghiệm thu parity truncation và phân ngành.")
    parser.add_argument(
        "--results",
        required=True,
        help="Đường dẫn thư mục kết quả (round-21 hoặc root runs)",
    )
    parser.add_argument(
        "--before-label",
        required=True,
        help="Nhãn lần chạy trước khi sửa (ví dụ: before)",
    )
    parser.add_argument(
        "--after-label",
        required=True,
        help="Nhãn lần chạy sau khi sửa (ví dụ: after)",
    )
    parser.add_argument(
        "--alphas",
        default=None,
        help="Đường dẫn alphas.yaml (mặc định docs/engine-parity/alphas.yaml)",
    )
    args = parser.parse_args()

    results_dir = Path(args.results)
    alphas_path = Path(args.alphas) if args.alphas else None

    eval_data = load_eval_data(
        results_dir=results_dir,
        before_label=args.before_label,
        after_label=args.after_label,
        alphas_path=alphas_path,
    )

    rows = evaluate_truncate_parity(eval_data)
    print(format_table(rows))

    for r in rows:
        if r.explanation:
            print(f"\n{r.explanation}")

    has_failure = any(r.status != "ĐẠT" for r in rows)
    return 1 if has_failure else 0


if __name__ == "__main__":
    sys.exit(main())
