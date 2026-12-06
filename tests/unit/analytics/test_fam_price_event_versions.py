import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MACRO = (ROOT / "analytics" / "dbt" / "macros" / "fam_price_body.sql").read_text(encoding="utf-8")


def _body() -> str:
    return "\n".join(
        line.split("--")[0] for line in re.sub(r"\{#.*?#\}", "", MACRO, flags=re.S).splitlines()
    )


def _cte(name: str) -> str:
    body = _body()
    match = re.search(rf"^{name} as \((.*?)^\)", body, flags=re.S | re.M)
    assert match, name
    return match.group(1)


def test_no_anonymous_subqueries() -> None:
    body = _body()
    assert "from (" not in body
    assert "join (" not in body
    assert "qualify" not in body.lower()


def test_each_event_relation_is_read_exactly_once_by_its_versioned_cte() -> None:
    body = _body()
    for rel, cte in [("split_rel", "split_versioned"), ("dividend_rel", "dividend_versioned"),
                     ("spinoff_rel", "spinoff_versioned")]:
        assert body.count("{{ " + rel + " }}") == 1, rel
        assert "{{ " + rel + " }}" in _cte(cte), rel


def test_snapped_ctes_read_latest_version_not_the_raw_relation() -> None:
    for snapped, latest in [("split_snapped", "split_latest"), ("dividend_snapped", "dividend_latest"),
                            ("spinoff_snapped", "spinoff_latest")]:
        text = _cte(snapped)
        assert f"from {latest} " in text, snapped
        assert "_rel }}" not in text.replace("next_trading_day_rel }}", ""), snapped


def test_versioned_ctes_partition_by_natural_key_and_order_by_known_from_desc() -> None:
    keys = {
        "split_versioned": "security_id, split_effective_date",
        "dividend_versioned": "security_id, ex_dividend_date",
        "spinoff_versioned": "security_id, spinoff_date, spunoff_symbol",
    }
    for cte, key in keys.items():
        text = re.sub(r"\s+", " ", _cte(cte))
        assert f"partition by {key} order by known_from desc, source_run_date desc" in text, cte


def test_latest_ctes_keep_only_rank_one() -> None:
    for latest, rn in [("split_latest", "__split_rn"), ("dividend_latest", "__dividend_rn"),
                       ("spinoff_latest", "__spinoff_rn")]:
        assert f"where {rn} = 1" in _cte(latest), latest


def _split_chain_sql() -> str:
    names = ["split_versioned", "split_latest", "split_snapped", "split_factor"]
    parts = []
    for name in names:
        text = _cte(name)
        text = text.replace("{{ split_rel }}", "split_rel")
        text = text.replace("{{ next_trading_day_rel }}", "next_trading_day_rel")
        parts.append(f"{name} as ({text})")
    return "with " + ",\n".join(parts) + "\nselect security_id, ex_date, price_factor, split_ratio from split_factor"


def _run(split_rows: list[tuple]) -> dict[tuple[str, str], tuple[float, float]]:
    import math
    from datetime import date

    conn = sqlite3.connect(":memory:")
    conn.create_function("exp", 1, lambda x: math.exp(x))
    conn.create_function("ln", 1, lambda x: math.log(x))
    conn.create_function(
        "datediff", 2, lambda a, b: (date.fromisoformat(a) - date.fromisoformat(b)).days
    )
    conn.execute(
        "create table split_rel (security_id text, split_effective_date text, numerator real, "
        "denominator real, known_from text, source_run_date text)"
    )
    conn.executemany("insert into split_rel values (?,?,?,?,?,?)", split_rows)
    conn.execute("create table next_trading_day_rel (calendar_date text, next_trading_day text)")
    conn.executemany(
        "insert into next_trading_day_rel values (?,?)",
        [("2025-02-11", "2025-02-11"), ("2025-02-15", "2025-02-17"), ("2025-02-16", "2025-02-17")],
    )
    sql = _split_chain_sql()
    sql = sql.replace("as double", "as real")
    return {(r[0], r[1]): (r[2], r[3]) for r in conn.execute(sql)}


def test_two_versions_of_one_split_count_once_and_different_events_still_multiply() -> None:
    gsat, other = "S021AB350F9DE730", "S0000000000000B1"
    result = _run([
        (gsat, "2025-02-11", 1, 15, "2025-02-11", "2026-10-07"),
        (gsat, "2025-02-11", 1, 15, "2026-10-13", "2026-10-13"),
        (other, "2025-02-11", 2, 1, "2025-02-11", "2025-02-11"),
        (other, "2025-02-15", 2, 1, "2025-02-15", "2025-02-15"),
        (other, "2025-02-16", 3, 1, "2025-02-16", "2025-02-16"),
    ])
    price, ratio = result[(gsat, "2025-02-11")]
    assert abs(ratio - 1 / 15) < 1e-12 and abs(price - 15) < 1e-9, (price, ratio)
    assert abs(result[(other, "2025-02-11")][1] - 2.0) < 1e-12
    assert abs(result[(other, "2025-02-17")][1] - 6.0) < 1e-12


def test_latest_known_from_wins_even_when_values_differ() -> None:
    sid = "S0000000000000C1"
    result = _run([
        (sid, "2025-02-11", 1, 3, "2025-02-11", "2025-02-11"),
        (sid, "2025-02-11", 1, 15, "2026-10-13", "2026-10-13"),
        (sid, "2025-02-11", 1, 5, "2026-10-13", "2026-10-01"),
    ])
    assert abs(result[(sid, "2025-02-11")][1] - 1 / 15) < 1e-12
