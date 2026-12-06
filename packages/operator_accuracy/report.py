from __future__ import annotations

import csv
from dataclasses import asdict, is_dataclass
import datetime as dt
import json
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from operator_accuracy.core import LABEL_SEVERITY, Label, Level
from operator_accuracy.runner import ResultRow, RunResult

UNCONFIRMED_V_OPS: dict[str, str] = {
    "ts_delay": "V-1",
    "ts_delta": "V-2",
    "ts_quantile": "V-3",
    "ts_backfill": "V-4",
    "last_diff_value": "V-5",
    "ts_decay_linear": "V-6",
    "ts_step": "V-7",
    "ts_regression": "V-8",
}


def run_id(result: RunResult) -> str:
    date_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    git_commit = str(result.environment.get("git_commit", "unknown"))[:7]
    
    data_id = "synthetic"
    for p in result.profiles:
        if "data_build_id" in p and p["data_build_id"]:
            data_id = str(p["data_build_id"])
            break

    return f"{date_str}-{git_commit}-{data_id}"


def _fmt_float(val: float | int | None) -> str:
    if val is None:
        return "—"
    try:
        f = float(val)
        if np.isnan(f):
            return "—"
        return f"{f:.3e}"
    except (ValueError, TypeError):
        return "—"


def _fmt_ratio(val: float | int | None) -> str:
    if val is None:
        return "—"
    try:
        f = float(val)
        if np.isnan(f):
            return "—"
        return f"{f:.3f}"
    except (ValueError, TypeError):
        return "—"


def _worst_label(labels: Sequence[str]) -> str:
    if not labels:
        return "—"

    def _sev(l_str: str) -> int:
        try:
            return LABEL_SEVERITY.get(Label(l_str), -1)
        except ValueError:
            return -1

    return max(labels, key=_sev)


def _serialize_for_json(obj: Any) -> Any:
    if is_dataclass(obj):
        return {k: _serialize_for_json(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {str(k): _serialize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize_for_json(x) for x in obj]
    if isinstance(obj, (np.floating, float)):
        return None if np.isnan(obj) else float(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _build_markdown_report(result: RunResult) -> str:
    lines: list[str] = []

    lines.append("# Báo cáo đo độ chính xác toán tử (Operator Accuracy Benchmark)")
    lines.append("")
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    lines.append(f"- **generated_at**: {now_iso}")
    lines.append(f"- **Python**: {result.environment.get('python', 'unknown')}")
    lines.append(f"- **Git commit**: {result.environment.get('git_commit', 'unknown')}")
    lines.append(f"- **Phiên bản Operator Registry**: {result.environment.get('operator_registry_version', 'unknown')}")
    lines.append(f"- **Phiên bản DSL**: {result.environment.get('dsl_version', 'unknown')}")
    lines.append("")
    lines.append("### Nguồn tham chiếu đã đăng ký")
    lines.append("")
    lines.append("| Nguồn | Phiên bản | Trạng thái |")
    lines.append("|---|---|---|")
    src_map = result.environment.get("sources", {})
    for src_id in sorted(src_map.keys()):
        ver = src_map[src_id]
        status = ver if ver else "Chưa cài đặt (NOT_INSTALLED)"
        lines.append(f"| `{src_id}` | {ver or '—'} | {status} |")
    lines.append("")

    lines.append("## Hồ sơ dữ liệu")
    lines.append("")
    sorted_profiles = sorted(result.profiles, key=lambda p: str(p.get("scenario", "")))
    for p in sorted_profiles:
        sc_name = p.get("scenario", "unknown")
        lines.append(f"### Kịch bản `{sc_name}`")
        lines.append(f"- **Số dòng**: {p.get('n_rows', 0):,}")
        lines.append(f"- **Số mã**: {p.get('n_symbols', 0)}")
        lines.append(f"- **Số ngày**: {p.get('n_dates', 0)} (từ `{p.get('date_min', '—')}` đến `{p.get('date_max', '—')}`)")
        
        nan_dict = p.get("nan_frac", {})
        if nan_dict:
            nan_strs = [f"`{k}`: {v:.1%}" for k, v in sorted(nan_dict.items())]
            lines.append(f"- **Tỉ lệ NaN**: {', '.join(nan_strs)}")
        else:
            lines.append("- **Tỉ lệ NaN**: không có thông tin")

        grp_dict = p.get("group_sizes", {})
        if grp_dict:
            grp_strs = [f"`{k}`: {v}" for k, v in sorted(grp_dict.items())]
            lines.append(f"- **Phân bố nhóm**: {', '.join(grp_strs)}")

        if "data_build_id" in p:
            lines.append(f"- **Data Build ID**: `{p['data_build_id']}`")
        if "source_snapshot_ids" in p:
            lines.append(f"- **Snapshot IDs**: `{p['source_snapshot_ids']}`")
        lines.append("")

    lines.append("## Bảng tóm tắt")
    lines.append("")
    lines.append("Tổng hợp độ bao phủ và sai số chuẩn hoá lớn nhất (NE) trên các nguồn tham chiếu đã công bố (chỉ tính native và kernel).")
    lines.append("")
    lines.append("| Toán tử | Ghi chú ngữ nghĩa | Số nguồn đã đo | Số lõi độc lập đã công bố | Sai số chuẩn hoá lớn nhất | Nhãn xấu nhất |")
    lines.append("|---|---|---|---|---|---|")

    ops_in_rows = sorted(list({r.operator for r in result.rows}))
    for op in ops_in_rows:
        op_rows = [r for r in result.rows if r.operator == op]

        v_code = UNCONFIRMED_V_OPS.get(op)
        note_v = f"ngữ nghĩa chưa xác nhận ({v_code})" if v_code else "—"

        measured_srcs = {
            r.source for r in op_rows
            if r.label not in (Label.NOT_INSTALLED.value, Label.NOT_APPLICABLE.value)
        }
        n_measured = len(measured_srcs)

        pub_cores = {
            r.core for r in op_rows
            if r.level in (Level.NATIVE.value, Level.KERNEL.value, "native", "kernel")
            and r.label not in (Label.NOT_INSTALLED.value, Label.NOT_APPLICABLE.value, Label.GATE_FAILED.value)
        }
        n_pub_cores = len(pub_cores)

        pub_rows_with_err = [
            r.norm_max_err for r in op_rows
            if r.level in (Level.NATIVE.value, Level.KERNEL.value, "native", "kernel")
            and r.label in (Label.MATCH.value, Label.MATCH_WITH_SHIM.value, Label.MISMATCH.value, Label.KNOWN_DIVERGENCE.value)
            and not np.isnan(r.norm_max_err)
        ]
        max_err_str = _fmt_float(max(pub_rows_with_err)) if pub_rows_with_err else "—"

        worst_lbl = _worst_label([r.label for r in op_rows])

        lines.append(f"| `{op}` | {note_v} | {n_measured} | {n_pub_cores} | {max_err_str} | `{worst_lbl}` |")
    lines.append("")

    lines.append("## Bảng chi tiết")
    lines.append("")
    lines.append("Chi tiết so sánh theo từng cặp toán tử và nguồn tham chiếu.")
    lines.append("")
    lines.append("| Toán tử | Nguồn | Mức | Lõi | Nhãn xấu nhất | Max NE | Max |sai số| | Max sai số thô | Mask min | Engine vs Def | Phân loại |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")

    op_src_groups: dict[tuple[str, str], list[ResultRow]] = {}
    for r in result.rows:
        key = (r.operator, r.source)
        op_src_groups.setdefault(key, []).append(r)

    for (op, src_id) in sorted(op_src_groups.keys()):
        grp = op_src_groups[(op, src_id)]
        lvl = grp[0].level
        core = grp[0].core
        w_lbl = _worst_label([r.label for r in grp])

        valid_nes = [r.norm_max_err for r in grp if not np.isnan(r.norm_max_err)]
        max_ne = _fmt_float(max(valid_nes)) if valid_nes else "—"

        valid_errs = [r.max_abs_err for r in grp if not np.isnan(r.max_abs_err)]
        max_err = _fmt_float(max(valid_errs)) if valid_errs else "—"

        valid_raws = [r.raw_max_abs_err for r in grp if r.raw_max_abs_err is not None and not np.isnan(r.raw_max_abs_err)]
        max_raw = _fmt_float(max(valid_raws)) if valid_raws else "—"

        valid_masks = [r.mask_agreement for r in grp if not np.isnan(r.mask_agreement)]
        min_mask = _fmt_ratio(min(valid_masks)) if valid_masks else "—"

        eng_defs = sorted(list({r.engine_vs_definition for r in grp if r.engine_vs_definition != "—"}))
        eng_def_str = ", ".join(eng_defs) if eng_defs else "—"

        cats = sorted(list({r.category for r in grp if r.category}))
        cat_str = ", ".join(cats) if cats else "—"

        lines.append(f"| `{op}` | `{src_id}` | `{lvl}` | `{core}` | `{w_lbl}` | {max_ne} | {max_err} | {max_raw} | {min_mask} | {eng_def_str} | {cat_str} |")
    lines.append("")

    lines.append("## Bảng quy ước")
    lines.append("")
    lines.append("Toàn bộ các quy ước điều chỉnh đầu vào (input_prep) và lớp đệm đầu ra (output_shim) đã sử dụng.")
    lines.append("")
    if result.conventions:
        lines.append("| Nguồn | Toán tử | Tên quy ước | Loại | Công thức | Lý do |")
        lines.append("|---|---|---|---|---|---|")
        sorted_convs = sorted(result.conventions, key=lambda c: (c["source"], c["operator"], c["name"]))
        for c in sorted_convs:
            lines.append(
                f"| `{c['source']}` | `{c['operator']}` | `{c['name']}` | `{c['kind']}` | `{c['formula']}` | {c['reason']} |"
            )
    else:
        lines.append("*(Không có quy ước nào được áp dụng)*")
    lines.append("")

    lines.append("## Cổng")
    lines.append("")
    lines.append("Kết quả kiểm định tính đúng đắn trên các ví dụ chuẩn (Gate) trước khi đưa vào đo lường diện rộng.")
    lines.append("")

    gate_failed_pairs = {
        (r.source, r.operator) for r in result.rows
        if r.label == Label.GATE_FAILED.value
    }

    gate_failures: list[tuple[str, str, int, list[str]]] = []
    for src_id, op in sorted(gate_failed_pairs):
        gres = result.gate.get(src_id, {}).get(op)
        if gres is not None:
            gate_failures.append((src_id, op, gres.checked, gres.failures))
        else:
            gate_failures.append((src_id, op, 0, ["Trượt cổng không rõ lý do"]))

    if gate_failures:
        lines.append("| Nguồn | Toán tử | Số ca kiểm tra | Chi tiết thất bại |")
        lines.append("|---|---|---|---|")
        for src_id, op, checked, fails in gate_failures:
            fails_str = "<br>".join(fails) if fails else "Trượt cổng không rõ lý do"
            lines.append(f"| `{src_id}` | `{op}` | {checked} | {fails_str} |")
    else:
        lines.append("Tất cả các nguồn tham chiếu đều vượt qua cổng kiểm định cho các toán tử đã hỗ trợ.")
    lines.append("")

    lines.append("## MISMATCH")
    lines.append("")

    mismatch_known_rows = [
        r for r in result.rows
        if r.label in (Label.MISMATCH.value, Label.KNOWN_DIVERGENCE.value)
    ]
    lines.append("### Bảng tổng hợp nguyên nhân")
    lines.append("")
    if mismatch_known_rows:
        categories = sorted(list({r.category or "chua_phan_loai" for r in mismatch_known_rows}))
        lines.append("| Phân loại nguyên nhân | khớp | lệch | — | Tổng |")
        lines.append("|---|---|---|---|---|")
        tot_khop = 0
        tot_lech = 0
        tot_dash = 0
        for cat in categories:
            cat_rows = [r for r in mismatch_known_rows if (r.category or "chua_phan_loai") == cat]
            c_khop = sum(1 for r in cat_rows if r.engine_vs_definition == "khớp")
            c_lech = sum(1 for r in cat_rows if r.engine_vs_definition == "lệch")
            c_dash = sum(1 for r in cat_rows if r.engine_vs_definition == "—")
            c_tot = len(cat_rows)
            tot_khop += c_khop
            tot_lech += c_lech
            tot_dash += c_dash
            lines.append(f"| `{cat}` | {c_khop} | {c_lech} | {c_dash} | {c_tot} |")
        grand_total = len(mismatch_known_rows)
        lines.append(f"| **Tổng cộng** | **{tot_khop}** | **{tot_lech}** | **{tot_dash}** | **{grand_total}** |")
    else:
        lines.append("*(Không có sai lệch nào)*")
    lines.append("")

    std_mismatches = [
        r for r in result.rows
        if r.label == Label.MISMATCH.value and r.scenario != "extreme"
    ]
    lines.append("### Sai lệch trên các kịch bản tiêu chuẩn")
    lines.append("")
    if std_mismatches:
        lines.append("| Toán tử | Ca kiểm thử | Kịch bản | Nguồn | Max NE | Max |sai số| | Max sai số thô | Engine vs Def | Phân loại | Ghi chú |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for r in sorted(std_mismatches, key=lambda x: (x.operator, x.case_id, x.scenario, x.source)):
            lines.append(
                f"| `{r.operator}` | `{r.case_id}` | `{r.scenario}` | `{r.source}` | {_fmt_float(r.norm_max_err)} | {_fmt_float(r.max_abs_err)} | {_fmt_float(r.raw_max_abs_err)} | {r.engine_vs_definition} | {r.category or '—'} | {r.note or '—'} |"
            )
    else:
        lines.append("Không có sai lệch (MISMATCH) nào trên các kịch bản tiêu chuẩn.")
    lines.append("")

    lines.append("### Sai lệch dưới áp lực số học (kịch bản extreme)")
    lines.append("")
    lines.append(
        "Kịch bản `extreme` được thiết kế để kiểm tra áp lực số học trong điều kiện khắc nghiệt "
        "(dải số 1e-12 đến 1e12 kết hợp đảo dấu và các giá trị sát 0). Trong điều kiện này, các thuật "
        "toán tích lũy số thực (như tổng lăn, phương sai lăn) giữa các thư viện tính toán khác nhau có "
        "sai số làm tròn số học tự nhiên rất lớn do hiện tượng mất độ chính xác hoặc tràn số, không phản "
        "ánh sai sót về mặt ngữ nghĩa toán tử (theo phán quyết Ruling R12 trong ledger). Do đó, các trường "
        "hợp sai lệch thuộc kịch bản này được tách riêng để theo dõi độc lập."
    )
    lines.append("")
    extreme_mismatches = [
        r for r in result.rows
        if r.label == Label.MISMATCH.value and r.scenario == "extreme"
    ]
    if extreme_mismatches:
        lines.append("| Toán tử | Ca kiểm thử | Nguồn | Max NE | Max |sai số| | Max sai số thô | Engine vs Def | Phân loại | Ghi chú |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for r in sorted(extreme_mismatches, key=lambda x: (x.operator, x.case_id, x.source)):
            lines.append(
                f"| `{r.operator}` | `{r.case_id}` | `{r.source}` | {_fmt_float(r.norm_max_err)} | {_fmt_float(r.max_abs_err)} | {_fmt_float(r.raw_max_abs_err)} | {r.engine_vs_definition} | {r.category or '—'} | {r.note or '—'} |"
            )
    else:
        lines.append("Không có sai lệch nào trên kịch bản extreme.")
    lines.append("")

    lines.append("### Sai lệch đã biết (KNOWN_DIVERGENCE)")
    lines.append("")
    known_divs = [r for r in result.rows if r.label == Label.KNOWN_DIVERGENCE.value]
    if known_divs:
        lines.append("| Toán tử | Ca kiểm thử | Kịch bản | Nguồn | Max NE | Max |sai số| | Engine vs Def | Phân loại | Lý do phê duyệt (reason) |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for r in sorted(known_divs, key=lambda x: (x.operator, x.case_id, x.scenario, x.source)):
            lines.append(
                f"| `{r.operator}` | `{r.case_id}` | `{r.scenario}` | `{r.source}` | {_fmt_float(r.norm_max_err)} | {_fmt_float(r.max_abs_err)} | {r.engine_vs_definition} | {r.category or '—'} | {r.note or '—'} |"
            )
    else:
        lines.append("Không có sai lệch đã biết nào.")
    lines.append("")

    lines.append("## Chú thích phương pháp")
    lines.append("")
    lines.append(
        "1. **Cổng kiểm định (Gate)**: Mọi nguồn tham chiếu phải tái tạo đúng các ví dụ số chuẩn từ tài liệu "
        "WorldQuant hoặc ví dụ tính tay trước khi được đưa vào đo lường diện rộng trên các tập dữ liệu."
    )
    lines.append(
        "2. **Lớp quy ước (Convention shim)**: Mọi biến đổi đại số đóng đưa đầu vào hoặc đầu ra của thư viện "
        "về chuẩn WorldQuant đều được khai báo công khai, minh bạch có tên, công thức và lý do, bảo toàn dữ liệu đo thô."
    )
    lines.append(
        "3. **Mức tham gia và đếm lõi độc lập**: Phân định rõ 5 mức triển khai (native, kernel, composed, "
        "definition, external); chỉ các triển khai native và kernel với thuật toán lõi (core) độc lập mới được tính "
        "là nguồn đã công bố nhằm phản ánh khách quan mức độ độc lập thực tế."
    )
    lines.append(
        "4. **Dung sai kiểm định (Ruling R16 thay thế Ruling R5)**: Áp dụng sai số chuẩn hoá theo thang của chuỗi "
        "NE = max|a − b| / S (với S = max|b| trên các ô hữu hạn chung, hoặc max|a| nếu S=0; cả hai 0 ⇒ NE=0). "
        "Ngưỡng NE: default 1e-9, rolling_moment 1e-7, exact so tuyệt đối từng ô (|a-b|==0). "
        "Sai số tương đối từng ô max_rel_err chỉ tính trên các ô có |b| >= 1e-6*S; tự động phân xử engine_vs_definition "
        "và phân loại nguyên nhân theo danh mục quy định."
    )
    lines.append(
        "5. **Quy chuẩn đối soát**: Chi tiết thiết kế và quy trình đối soát được quy định tại đặc tả kỹ thuật: "
        "`docs/superpowers/specs/2026-09-25-operator-accuracy-benchmark-design.md`."
    )
    lines.append("")

    return "\n".join(lines)


def write_report(result: RunResult, out_dir: Path) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    md_content = _build_markdown_report(result)
    md_path = out_dir / "report.md"
    md_path.write_text(md_content, encoding="utf-8")

    csv_path = out_dir / "results.csv"
    fieldnames = [
        "operator", "case_id", "expression", "scenario", "source", "source_version",
        "level", "core", "label", "n_rows", "n_compared", "mask_agreement",
        "max_abs_err", "max_rel_err", "rmse", "p99_abs_err",
        "norm_max_err", "nrmse",
        "raw_max_abs_err",
        "conventions", "note",
        "engine_vs_definition", "category"
    ]
    sorted_rows = sorted(result.rows, key=lambda r: (r.operator, r.case_id, r.scenario, r.source))
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in sorted_rows:
            row_dict = {
                "operator": r.operator,
                "case_id": r.case_id,
                "expression": r.expression,
                "scenario": r.scenario,
                "source": r.source,
                "source_version": r.source_version,
                "level": r.level,
                "core": r.core,
                "label": r.label,
                "n_rows": r.n_rows,
                "n_compared": r.n_compared,
                "mask_agreement": str(r.mask_agreement),
                "max_abs_err": str(r.max_abs_err),
                "max_rel_err": str(r.max_rel_err),
                "rmse": str(r.rmse),
                "p99_abs_err": str(r.p99_abs_err),
                "norm_max_err": str(r.norm_max_err),
                "nrmse": str(r.nrmse),
                "raw_max_abs_err": str(r.raw_max_abs_err) if r.raw_max_abs_err is not None else "",
                "conventions": ";".join(r.conventions),
                "note": r.note,
                "engine_vs_definition": r.engine_vs_definition,
                "category": r.category,
            }
            writer.writerow(row_dict)

    json_path = out_dir / "results.json"
    json_payload = _serialize_for_json(result)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_payload, f, indent=2, ensure_ascii=False)

    return {"md": md_path, "csv": csv_path, "json": json_path}


def update_catalog(
    result: RunResult,
    csv_path: Path = Path("docs/operator-audit/operators.csv"),
) -> None:
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file catalog: {csv_path}")

    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        if fieldnames is None:
            raise ValueError(f"File {csv_path} không có tiêu đề cột")
        rows = list(reader)

    for row in rows:
        op = row.get("operator", "").strip()
        if not op:
            continue

        matched_sources = sorted(list({
            r.source for r in result.rows
            if r.operator == op and r.label in (Label.MATCH.value, Label.MATCH_WITH_SHIM.value)
        }))
        row["accuracy_tested"] = ";".join(matched_sources)

        candidates = [
            r for r in result.rows
            if r.operator == op
            and r.label in (Label.MATCH.value, Label.MATCH_WITH_SHIM.value)
            and r.level in (Level.NATIVE.value, Level.KERNEL.value, "native", "kernel")
            and not np.isnan(r.max_abs_err)
        ]

        if candidates:
            curated_cands = [r for r in candidates if r.scenario.startswith("curated:")]
            chosen_cands = curated_cands if curated_cands else candidates
            max_err = max(r.max_abs_err for r in chosen_cands)
            row["max_abs_error"] = f"{max_err:.3e}"
        else:
            row["max_abs_error"] = ""

    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
