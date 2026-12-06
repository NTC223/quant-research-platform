import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
MACRO_PATH = DBT / "macros" / "drop_superseded_filing_versions.sql"
MACRO = MACRO_PATH.read_text(encoding="utf-8")
FUNDAMENTALS = (DBT / "macros" / "std_fundamentals_model.sql").read_text(encoding="utf-8")
SHARE_COUNT = (
    DBT / "models" / "standardize" / "product" / "std_pd_share_count_observation.sql"
).read_text(encoding="utf-8")


def _body() -> str:
    return re.sub(r"\{#.*?#\}", "", MACRO, flags=re.S)


def test_macro_has_no_anonymous_subqueries_and_uses_anti_join() -> None:
    body = _body()
    assert "from (" not in body
    assert "join (" not in body
    assert "left anti join" in body


def test_macro_compares_filing_date_strictly_and_first_known_from_inclusively() -> None:
    body = _body()
    assert "later.filing_date > v.filing_date" in body
    assert "later.first_known_from <= v.known_from" in body


def test_macro_internal_ctes_are_prefixed_by_output_name() -> None:
    assert "_dsf_{{ output_cte }}_first" in MACRO
    assert "_dsf_{{ output_cte }}_shadowed" in MACRO


def test_fundamentals_model_drops_superseded_versions_before_collision_step() -> None:
    chain = FUNDAMENTALS.index("{{ bitemporal_version_chain(\n    source_cte='_sfm_mapped'")
    drop = FUNDAMENTALS.index("drop_superseded_filing_versions(")
    collision = FUNDAMENTALS.index("_sfm_collision_ranked as (")
    assert chain < drop < collision
    assert "period_key_cols=['reporting_security_id', 'fiscal_year', 'period']" in FUNDAMENTALS
    assert "output_cte='_sfm_live_versions'" in FUNDAMENTALS
    assert "from _bvc_versioned" not in FUNDAMENTALS[collision:]
    assert "from _sfm_live_versions" in FUNDAMENTALS[collision:]


def test_share_count_model_drops_superseded_versions_before_collision_step() -> None:
    chain = SHARE_COUNT.index("{{ bitemporal_version_chain(")
    drop = SHARE_COUNT.index("drop_superseded_filing_versions(")
    collision = SHARE_COUNT.index("collision_ranked as (")
    assert chain < drop < collision
    assert "period_key_cols=['reporting_security_id', 'observation_date']" in SHARE_COUNT
    assert "output_cte='live_versions'" in SHARE_COUNT
    assert "from _bvc_versioned" not in SHARE_COUNT[collision:]
    assert "from live_versions" in SHARE_COUNT[collision:]


def _render(source_cte: str, period_key_cols: list[str], output_cte: str) -> str:
    text = _body()
    text = re.sub(r"\{%-?\s*macro .*?%\}", "", text, flags=re.S)
    text = re.sub(r"\{%-?\s*endmacro\s*%\}", "", text)

    def expand(match: re.Match) -> str:
        return "".join(match.group(1).replace("{{ col }}", col) for col in period_key_cols)

    text = re.sub(
        r"\{%-?\s*for col in period_key_cols\s*%\}(.*?)\{%-?\s*endfor\s*%\}", expand, text, flags=re.S
    )
    text = text.replace("{{ period_key_cols | join(', ') }}", ", ".join(period_key_cols))
    text = text.replace("{{ source_cte }}", source_cte).replace("{{ output_cte }}", output_cte)
    assert "{{" not in text and "{%" not in text
    return text


def _to_sqlite(sql: str) -> str:
    pattern = re.compile(
        r"left anti join (\w+) (\w+)\s+on(.*?)\n\)", flags=re.S
    )
    return pattern.sub(
        lambda m: f"where not exists (select 1 from {m.group(1)} {m.group(2)} where{m.group(3)}\n))",
        sql,
    )


def _survivors(rows: list[tuple]) -> set[tuple]:
    sql = _to_sqlite(_render("src", ["sid", "fy", "per"], "out"))
    con = sqlite3.connect(":memory:")
    con.execute("create table t (sid text, fy int, per text, filing_date text, known_from text)")
    con.executemany("insert into t values (?,?,?,?,?)", rows)
    query = "with src as (select * from t),\n" + sql + "\nselect * from out"
    return set(con.execute(query).fetchall())


def test_semantics_newer_filing_hides_old_filing_correction() -> None:
    old_first = ("A", 2026, "Q2", "2026-07-23", "2026-07-23")
    old_fix = ("A", 2026, "Q2", "2026-07-23", "2026-10-13")
    newer = ("A", 2026, "Q2", "2026-10-01", "2026-10-01")
    single = [("B", 2026, "Q1", "2026-04-20", "2026-04-20"), ("B", 2026, "Q1", "2026-04-20", "2026-10-13")]
    old_a = ("C", 2026, "Q3", "2026-01-05", "2026-01-10")
    old_b = ("C", 2026, "Q3", "2026-01-05", "2026-02-01")
    later = ("C", 2026, "Q3", "2026-03-01", "2026-03-01")

    survivors = _survivors([old_first, old_fix, newer, *single, old_a, old_b, later])

    assert survivors == {old_first, newer, *single, old_a, old_b, later}
    assert old_fix not in survivors
