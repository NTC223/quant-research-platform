import pathlib


def test_no_sqlalchemy_import_left_in_apps():
    offenders = [
        str(p) for p in pathlib.Path("apps").rglob("*.py")
        if "sqlalchemy" in p.read_text().lower()
    ]
    assert not offenders, f"còn SQLAlchemy ở: {offenders}"


def test_dependency_removed():
    for path in ("apps/api/pyproject.toml", "apps/worker/pyproject.toml"):
        src = pathlib.Path(path).read_text().lower()
        assert "sqlalchemy" not in src
        assert "psycopg2" not in src
