from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODELING_DIR = ROOT / "pipelines" / "modeling"

BANNED_STRINGS = [
    "full_refresh",
    "--full-refresh",
    "correction",
    "calendar_change_before",
    "new_scope_securities",
]


def test_modeling_python_has_no_full_refresh():
    violations = []
    py_files = sorted(MODELING_DIR.glob("*.py"))
    assert py_files, f"Không tìm thấy file python nào trong {MODELING_DIR}"
    for py_file in py_files:
        text = py_file.read_text(encoding="utf-8")
        for banned in BANNED_STRINGS:
            if banned in text:
                violations.append(f"{py_file.name}: chứa '{banned}'")
    assert not violations, "Tìm thấy chuỗi cấm trong pipelines/modeling/*.py:\n" + "\n".join(violations)
