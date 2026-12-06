import json
import shlex
import subprocess
import sys

import pytest

_UNIVERSE_VARS_RAW = subprocess.run(
    [sys.executable, "-m", "pipelines.modeling.universe_vars"],
    capture_output=True,
    text=True,
    check=True,
).stdout.strip()
_UNIVERSE_VARS = json.loads(_UNIVERSE_VARS_RAW)

SCHEMA = "pit_restatement_test"


def _run_dbt(command: str) -> None:
    parts = []
    for part in command.split("&&"):
        p = part.strip()
        if ("dbt seed" in p or "dbt build" in p or "dbt run" in p) and "--vars" not in p:
            p = f"{p} --vars {shlex.quote(_UNIVERSE_VARS_RAW)}"
        parts.append(p)
    full_command = " && ".join(parts)
    cmd = [
        "docker", "compose", "--env-file", ".env", "-f", "infra/docker-compose.yml",
        "run", "--rm", "--no-deps", "--entrypoint", "sh", "dbt", "-c", full_command,
    ]
    subprocess.run(cmd, check=True)


def _beeline(sql: str) -> str:
    result = subprocess.run(
        [
            "docker", "exec", "spark-thriftserver",
            "beeline", "-u", "jdbc:hive2://localhost:10000",
            "--silent=true", "--outputformat=csv2", "-e", sql,
        ],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def _as_of(reporting_security_id: str, fiscal_year: int, period: str, as_of_date: str) -> str:
    return _beeline(f"""
        with visible as (
            select revenue, row_number() over (
                partition by reporting_security_id, fiscal_year, period
                order by known_from desc
            ) as v
            from lakehouse.{SCHEMA}.std_ac_income_statement
            where known_from <= date '{as_of_date}'
              and reporting_security_id = '{reporting_security_id}' and fiscal_year = {fiscal_year} and period = '{period}'
        )
        select revenue from visible where v = 1;
    """)


@pytest.fixture(scope="module")
def built_schema():
    _beeline(f"""
        create or replace view lakehouse.{SCHEMA}.std_pd_security as select * from lakehouse.standardize.std_pd_security;
        create or replace view lakehouse.{SCHEMA}.std_pd_security_identifier as select * from lakehouse.standardize.std_pd_security_identifier;
    """)
    vars_payload = json.dumps({**_UNIVERSE_VARS, "env_standardize": SCHEMA})
    _run_dbt(
        f"dbt seed --select seed_market_calendar --vars {shlex.quote(vars_payload)} && "
        f"dbt run --select std_cm_session_calendar std_cm_publisher_calendar --vars {shlex.quote(vars_payload)} && "
        f"dbt run --select std_ac_income_statement --vars {shlex.quote(vars_payload)}"
    )
    yield
    _beeline(f"""
        drop table if exists lakehouse.{SCHEMA}.std_ac_income_statement purge;
        drop table if exists lakehouse.{SCHEMA}.std_cm_session_calendar purge;
        drop table if exists lakehouse.{SCHEMA}.std_cm_publisher_calendar purge;
        drop table if exists lakehouse.{SCHEMA}.seed_market_calendar purge;
        drop view if exists lakehouse.{SCHEMA}.std_pd_security;
        drop view if exists lakehouse.{SCHEMA}.std_pd_security_identifier;
    """)


@pytest.fixture(scope="module")
def restated_key(built_schema):
    row = _beeline(f"""
        select reporting_security_id, fiscal_year, period, known_from, revenue
        from lakehouse.{SCHEMA}.std_ac_income_statement
        where revenue is not null
        order by known_from desc limit 1;
    """).splitlines()[-1]
    reporting_security_id, fiscal_year, period, known_from, revenue = row.split(",")
    original_revenue = float(revenue)
    restated_revenue = original_revenue * 2 + 1

    _beeline(f"""
        insert into lakehouse.{SCHEMA}.std_ac_income_statement
        select
            reporting_security_id, fiscal_year, period,
            cast({restated_revenue} as decimal(28, 4)) as revenue,
            cost_of_revenue, gross_profit, research_and_development_expenses,
            selling_general_and_administrative_expenses, operating_expenses,
            operating_income, interest_expense, ebit, ebitda, income_before_tax,
            income_tax_expense, net_income_consolidated, net_income_noncontrolling,
            net_income, preferred_dividends_impact, net_income_common,
            net_income_from_discontinued_operations, eps_basic, eps_diluted,
            weighted_average_shs_out, weighted_average_shs_out_dil,
            dividends_per_share, source_run_date,
            date '2099-01-01' as known_from,
            'system_time' as known_from_basis
        from lakehouse.{SCHEMA}.std_ac_income_statement
        where reporting_security_id = '{reporting_security_id}' and fiscal_year = {int(fiscal_year)}
          and period = '{period}' and known_from = date '{known_from}';
    """)
    return {
        "reporting_security_id": reporting_security_id,
        "fiscal_year": int(fiscal_year),
        "period": period,
        "original_revenue": original_revenue,
        "restated_revenue": restated_revenue,
    }


def test_restatement_does_not_rewrite_the_past(restated_key):
    k = restated_key

    count = _beeline(f"""
        select count(*) from lakehouse.{SCHEMA}.std_ac_income_statement
        where reporting_security_id = '{k["reporting_security_id"]}' and fiscal_year = {k["fiscal_year"]}
          and period = '{k["period"]}';
    """).splitlines()[-1]
    assert int(count) >= 2, "đính chính đã GHI ĐÈ bản gốc thay vì thêm phiên bản"

    still_original = _as_of(k["reporting_security_id"], k["fiscal_year"], k["period"], "2098-12-31")
    assert float(still_original.splitlines()[-1]) == pytest.approx(k["original_revenue"])

    now_restated = _as_of(k["reporting_security_id"], k["fiscal_year"], k["period"], "2099-06-01")
    assert float(now_restated.splitlines()[-1]) == pytest.approx(k["restated_revenue"])


def test_the_test_can_go_red(restated_key):
    k = restated_key

    latest_regardless = float(_beeline(f"""
        select revenue from lakehouse.{SCHEMA}.std_ac_income_statement
        where reporting_security_id = '{k["reporting_security_id"]}' and fiscal_year = {k["fiscal_year"]}
          and period = '{k["period"]}'
        order by known_from desc limit 1;
    """).splitlines()[-1])

    as_of_before = float(
        _as_of(k["reporting_security_id"], k["fiscal_year"], k["period"], "2098-12-31").splitlines()[-1]
    )

    assert latest_regardless == pytest.approx(k["restated_revenue"])
    assert as_of_before != pytest.approx(latest_regardless), (
        "truy vấn as-of và 'lấy bản mới nhất' cho cùng kết quả -- known_from "
        "không có tác dụng gì, và test đính chính ở trên không chứng minh được gì"
    )
