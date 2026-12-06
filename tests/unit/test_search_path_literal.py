import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_no_research_public_literal():
    forbidden = "research" + ",public"
    hits = []
    for base_dir in ("apps", "tests"):
        for path in sorted((ROOT / base_dir).rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts:
                continue
            if path.suffix == ".pyc":
                continue
            if path.name == "test_search_path_literal.py":
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, PermissionError):
                continue
            if forbidden in content:
                hits.append(str(path.relative_to(ROOT)))

    assert not hits, f"Found forbidden literal '{forbidden}' in: {hits}"
