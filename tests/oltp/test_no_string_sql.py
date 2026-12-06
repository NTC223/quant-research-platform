import ast
import pathlib
import re

SQL_WORDS = ("select ", "insert ", "update ", "delete ", "where ")
DB_DIRS = [
    pathlib.Path("apps/api/app/db"),
    pathlib.Path("apps/worker/app/db"),
]

_SAFE_NAME_RE = re.compile(r"^_[A-Z][A-Z_]*$|^[a-z_]+_sql$")


def _is_safe_interpolation(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and bool(_SAFE_NAME_RE.match(node.id))


def _fstrings_with_sql(path: pathlib.Path) -> list[int]:
    tree = ast.parse(path.read_text())
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr):
            continue
        literal = "".join(
            p.value.lower() for p in node.values if isinstance(p, ast.Constant)
        )
        if not any(word in literal for word in SQL_WORDS):
            continue
        if "$" in literal:
            continue
        interpolated = [v.value for v in node.values if isinstance(v, ast.FormattedValue)]
        if interpolated and all(_is_safe_interpolation(v) for v in interpolated):
            continue
        bad.append(node.lineno)
    return bad


def test_no_value_interpolation_in_sql():
    offenders = {}
    for directory in DB_DIRS:
        for path in directory.rglob("*.py"):
            lines = _fstrings_with_sql(path)
            if lines:
                offenders[str(path)] = lines
    assert not offenders, (
        "SQL ghép chuỗi không có placeholder $n: " + str(offenders)
    )


def test_still_catches_raw_value_interpolated_without_placeholder(tmp_path):
    bad_file = tmp_path / "bad.py"
    bad_file.write_text(
        "async def get_user(conn, username):\n"
        "    return await conn.fetchrow(f\"select * from users where username = '{username}'\")\n"
    )
    assert _fstrings_with_sql(bad_file) == [2]


def test_allows_safe_column_list_and_prebuilt_sql_fragment_interpolation(tmp_path):
    good_file = tmp_path / "good.py"
    good_file.write_text(
        "_COLUMNS = 'id, slug, name'\n\n"
        "async def list_topics(conn):\n"
        "    return await conn.fetch(f\"select {_COLUMNS} from community_topics order by sort_order\")\n\n"
        "async def count_combined(conn, union_sql, *values):\n"
        "    return await conn.fetchval(f\"select count(*) from ({union_sql}) combined\", *values)\n"
    )
    assert _fstrings_with_sql(good_file) == []
