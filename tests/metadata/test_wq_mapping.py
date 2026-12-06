import importlib.util
from pathlib import Path

from alpha_dsl.yaml_catalog import load_catalog_dir

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_wq_mapping", ROOT / "scripts" / "dev" / "metadata" / "check_wq_mapping.py"
)
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)

NAMES = load_catalog_dir(checker.FIELDS_DIR).names()


def test_wq_mapping_valid():
    assert checker.check(checker.load_mappings(), NAMES) == []


def test_wq_mapping_does_not_leak_into_catalog():
    assert "wq_mapping" not in NAMES and "mappings" not in NAMES


def test_checker_flags_unknown_name_and_bad_status():
    bad = [{"name": "khong_co", "wq_id": None, "wq_title": None, "wq_dataset": None,
            "status": "identical", "note": "", "evidence": None}]
    errs = checker.check(bad, NAMES)
    assert any("không có trong catalog" in e for e in errs)
    assert any("wq_id null" in e for e in errs)
