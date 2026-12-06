from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"

HAND_ROLLED_MARKERS = ("lag(attr_hash)", "prev_hash is null or attr_hash != prev_hash")

ALLOWED_SYSTEM_TIME: set[str] = set()

PROBE_MODELS = {
    "std_cm_l2_probe",
    "std_cm_rewrite_floor_probe",
    "std_cm_bvc_probe",
    "std_cm_bvc_probe_system_time",
    "std_cm_bvc_probe_roll",
}


def _models_with_known_from() -> list[Path]:
    return [
        p for p in MODELS.rglob("std_*.sql")
        if p.stem not in PROBE_MODELS and "known_from" in p.read_text(encoding="utf-8")
    ]


def test_no_model_hand_rolls_the_bitemporal_idiom() -> None:
    offenders = []
    for path in _models_with_known_from():
        text = path.read_text(encoding="utf-8")
        if any(marker in text for marker in HAND_ROLLED_MARKERS):
            offenders.append(path.name)
    assert not offenders, (
        f"{len(offenders)} model tự viết tay chuỗi bitemporal thay vì gọi "
        f"bitemporal_version_chain: {sorted(offenders)}"
    )


def test_no_model_anchors_first_version_to_run_date() -> None:
    offenders = []
    for path in _models_with_known_from():
        if path.stem in ALLOWED_SYSTEM_TIME or path.stem in PROBE_MODELS:
            continue
        text = path.read_text(encoding="utf-8")
        if "first_known_from_is_system_time=true" in text:
            offenders.append(path.name)
    assert not offenders, (
        f"model neo bản đầu vào run_date: {sorted(offenders)}. "
        "Nếu nguồn thật sự không có ngày nghiệp vụ nào, ghi miễn trừ vào spec "
        "2026-08-30-classification-pit-anchor-design.md §2 rồi thêm vào ALLOWED_SYSTEM_TIME."
    )
