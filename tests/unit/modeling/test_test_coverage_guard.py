import json

import pytest

from pipelines.modeling.test_coverage_guard import RUN_ELSEWHERE, main, unrun_tests


def _manifest(*test_names: str) -> dict:
    nodes = {f"test.alpha_lakehouse_dbt.{name}": {"resource_type": "test"} for name in test_names}
    nodes["model.alpha_lakehouse_dbt.std_pd_security"] = {"resource_type": "model"}
    return {"nodes": nodes}


def _run_results(**status_by_test: str) -> dict:
    return {
        "results": [
            {"unique_id": f"test.alpha_lakehouse_dbt.{name}", "status": status}
            for name, status in status_by_test.items()
        ]
    }


def test_passes_when_every_declared_test_ran_in_some_step():
    manifest = _manifest("a", "b")

    assert unrun_tests(manifest, [_run_results(a="pass"), _run_results(b="warn")], allowed=frozenset()) == []


def test_reports_a_declared_test_no_step_ran():
    manifest = _manifest("a", "b", "c")

    missing = unrun_tests(manifest, [_run_results(a="pass")], allowed=frozenset())

    assert missing == ["test.alpha_lakehouse_dbt.b", "test.alpha_lakehouse_dbt.c"]


def test_a_skipped_test_does_not_count_as_run():
    manifest = _manifest("a")

    assert unrun_tests(manifest, [_run_results(a="skipped")], allowed=frozenset()) == [
        "test.alpha_lakehouse_dbt.a"
    ]


def test_an_allowed_test_may_stay_unrun():
    manifest = _manifest("a", "pit")

    assert (
        unrun_tests(
            manifest, [_run_results(a="pass")], allowed=frozenset({"test.alpha_lakehouse_dbt.pit"})
        )
        == []
    )


def test_an_allowed_name_that_is_no_longer_declared_is_an_error():
    with pytest.raises(ValueError, match="gone"):
        unrun_tests(
            _manifest("a"), [_run_results(a="pass")], allowed=frozenset({"test.alpha_lakehouse_dbt.gone"})
        )


def test_the_only_exemptions_are_the_two_pit_fixture_tests():
    assert RUN_ELSEWHERE == frozenset(
        {
            "test.alpha_lakehouse_dbt.assert_curated_asof_picks_right_version",
            "test.alpha_lakehouse_dbt.assert_curated_no_lookahead",
        }
    )


def test_cli_exits_non_zero_and_names_the_unrun_tests(tmp_path, capsys):
    pit = sorted(name.rsplit(".", 1)[1] for name in RUN_ELSEWHERE)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(_manifest("a", "b", *pit)), encoding="utf-8")
    results = tmp_path / "step.json"
    results.write_text(json.dumps(_run_results(a="pass")), encoding="utf-8")

    code = main(["--manifest", str(manifest), "--run-results", str(results)])

    assert code == 1
    assert "test.alpha_lakehouse_dbt.b" in capsys.readouterr().out


def test_cli_exits_zero_when_coverage_is_complete(tmp_path, capsys):
    pit = sorted(name.rsplit(".", 1)[1] for name in RUN_ELSEWHERE)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(_manifest("a", *pit)), encoding="utf-8")
    results = tmp_path / "step.json"
    results.write_text(json.dumps(_run_results(a="pass")), encoding="utf-8")

    assert main(["--manifest", str(manifest), "--run-results", str(results)]) == 0
    assert "1 / 3" in capsys.readouterr().out


def test_unit_tests_are_not_counted_as_declared_tests():
    manifest = _manifest("a")
    manifest["nodes"]["unit_test.alpha_lakehouse_dbt.ut1"] = {"resource_type": "unit_test"}
    manifest["unit_tests"] = {"unit_test.alpha_lakehouse_dbt.ut2": {"resource_type": "unit_test"}}

    assert unrun_tests(manifest, [_run_results(a="pass")], allowed=frozenset()) == []


def test_cli_ignores_unit_tests_in_manifest(tmp_path, capsys):
    pit = sorted(name.rsplit(".", 1)[1] for name in RUN_ELSEWHERE)
    manifest = tmp_path / "manifest.json"
    m = _manifest("a", *pit)
    m["nodes"]["unit_test.alpha_lakehouse_dbt.ut1"] = {"resource_type": "unit_test"}
    m["unit_tests"] = {"unit_test.alpha_lakehouse_dbt.ut2": {"resource_type": "unit_test"}}
    manifest.write_text(json.dumps(m), encoding="utf-8")
    results = tmp_path / "step.json"
    results.write_text(json.dumps(_run_results(a="pass")), encoding="utf-8")

    assert main(["--manifest", str(manifest), "--run-results", str(results)]) == 0
    assert "1 / 3" in capsys.readouterr().out


def test_unrun_tests_with_selection():
    manifest = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_pd_security": {
                "name": "std_pd_security",
                "resource_type": "model",
            },
            "model.alpha_lakehouse_dbt.curated_fields_price_daily": {
                "name": "curated_fields_price_daily",
                "resource_type": "model",
            },
            "model.alpha_lakehouse_dbt.curated_fields_vwap_daily": {
                "name": "curated_fields_vwap_daily",
                "resource_type": "model",
            },
            "test.alpha_lakehouse_dbt.test_sec": {
                "resource_type": "test",
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_pd_security"]},
            },
            "test.alpha_lakehouse_dbt.test_price": {
                "resource_type": "test",
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.curated_fields_price_daily"]},
            },
            "test.alpha_lakehouse_dbt.test_vwap": {
                "resource_type": "test",
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.curated_fields_vwap_daily"]},
            },
        }
    }
    sel = ["std_pd_security", "curated_fields_price_daily"]

    missing = unrun_tests(
        manifest,
        [_run_results(test_sec="pass", test_price="pass")],
        allowed=frozenset(),
        selection=sel,
    )
    assert missing == []

    missing_price = unrun_tests(
        manifest,
        [_run_results(test_sec="pass")],
        allowed=frozenset(),
        selection=sel,
    )
    assert missing_price == ["test.alpha_lakehouse_dbt.test_price"]


def test_cli_ignores_non_existent_run_results_file(tmp_path, capsys):
    manifest = tmp_path / "manifest.json"
    nodes = {
        "model.alpha_lakehouse_dbt.std_pd_security": {
            "name": "std_pd_security",
            "resource_type": "model",
        },
        "test.alpha_lakehouse_dbt.test_sec": {
            "resource_type": "test",
            "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_pd_security"]},
        },
    }
    for pit in RUN_ELSEWHERE:
        nodes[pit] = {"resource_type": "test"}
    manifest.write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
    results1 = tmp_path / "dbt_build_standardize.json"
    results1.write_text(json.dumps(_run_results(test_sec="pass")), encoding="utf-8")
    missing_results = tmp_path / "dbt_build_curated.json"

    code = main([
        "--manifest", str(manifest),
        "--run-results", str(results1), str(missing_results),
        "--selection", "std_pd_security",
    ])
    assert code == 0
    assert "data tests run: 1 / 1" in capsys.readouterr().out


def test_hybrid_singular_test_skipped_when_curated_step_does_not_run():
    manifest = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_cm_session_calendar": {
                "name": "std_cm_session_calendar",
                "resource_type": "model",
                "tags": ["layer::standardize"],
            },
            "model.alpha_lakehouse_dbt.curated_fact_market_cap_observation": {
                "name": "curated_fact_market_cap_observation",
                "resource_type": "model",
                "tags": ["layer::curated"],
            },
            "test.alpha_lakehouse_dbt.assert_curated_fact_known_from_not_before_event": {
                "resource_type": "test",
                "depends_on": {
                    "nodes": [
                        "model.alpha_lakehouse_dbt.std_cm_session_calendar",
                        "model.alpha_lakehouse_dbt.curated_fact_market_cap_observation",
                    ]
                },
            },
            "test.alpha_lakehouse_dbt.test_calendar_std": {
                "resource_type": "test",
                "depends_on": {
                    "nodes": [
                        "model.alpha_lakehouse_dbt.std_cm_session_calendar",
                    ]
                },
            },
        }
    }
    sel = ["std_cm_session_calendar", "curated_fact_market_cap_observation"]
    std_results = _run_results(test_calendar_std="pass")

    missing_skipped = unrun_tests(
        manifest,
        [std_results],
        allowed=frozenset(),
        selection=sel,
        curated_ran=False,
    )
    assert missing_skipped == []

    missing_ran = unrun_tests(
        manifest,
        [std_results],
        allowed=frozenset(),
        selection=sel,
        curated_ran=True,
    )
    assert missing_ran == [
        "test.alpha_lakehouse_dbt.assert_curated_fact_known_from_not_before_event"
    ]


def test_cli_hybrid_singular_test_behavior_with_curated_step(tmp_path, capsys):
    manifest = tmp_path / "manifest.json"
    nodes = {
        "model.alpha_lakehouse_dbt.std_cm_session_calendar": {
            "name": "std_cm_session_calendar",
            "resource_type": "model",
            "tags": ["layer::standardize"],
        },
        "model.alpha_lakehouse_dbt.curated_fields_price_daily": {
            "name": "curated_fields_price_daily",
            "resource_type": "model",
            "tags": ["layer::curated"],
        },
        "test.alpha_lakehouse_dbt.assert_hybrid": {
            "resource_type": "test",
            "depends_on": {
                "nodes": [
                    "model.alpha_lakehouse_dbt.std_cm_session_calendar",
                    "model.alpha_lakehouse_dbt.curated_fields_price_daily",
                ]
            },
        },
        "test.alpha_lakehouse_dbt.test_std": {
            "resource_type": "test",
            "depends_on": {
                "nodes": ["model.alpha_lakehouse_dbt.std_cm_session_calendar"]
            },
        },
    }
    for pit in RUN_ELSEWHERE:
        nodes[pit] = {"resource_type": "test"}
    manifest.write_text(json.dumps({"nodes": nodes}), encoding="utf-8")

    results_std = tmp_path / "dbt_build_standardize.json"
    results_std.write_text(json.dumps(_run_results(test_std="pass")), encoding="utf-8")
    results_cur = tmp_path / "dbt_build_curated.json"

    code_skip = main([
        "--manifest", str(manifest),
        "--run-results", str(results_std), str(results_cur),
        "--selection", "std_cm_session_calendar", "curated_fields_price_daily",
    ])
    assert code_skip == 0

    results_cur.write_text(json.dumps(_run_results()), encoding="utf-8")
    code_ran = main([
        "--manifest", str(manifest),
        "--run-results", str(results_std), str(results_cur),
        "--selection", "std_cm_session_calendar", "curated_fields_price_daily",
    ])
    assert code_ran == 1
    assert "test.alpha_lakehouse_dbt.assert_hybrid" in capsys.readouterr().out


