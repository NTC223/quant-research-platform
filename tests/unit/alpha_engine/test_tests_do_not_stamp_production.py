import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
READERS = [
    ROOT / "tests" / "curated" / "test_read_contract.py",
    ROOT / "tests" / "curated" / "test_engine_read_path.py",
]


def _code(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r'"""[\s\S]*?"""', "", text)
    return re.sub(r"#[^\n]*", "", text)


def test_reader_tests_do_not_call_stamp() -> None:
    for path in READERS:
        code = _code(path)
        assert "stamp(" not in code, path.name
        assert "new_build_id" not in code, path.name


def test_reader_tests_read_the_latest_existing_build() -> None:
    for path in READERS:
        assert "latest_common_build_id(catalog, ENGINE_TABLES)" in _code(path), path.name
