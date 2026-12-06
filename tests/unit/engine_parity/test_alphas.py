import textwrap

import pytest

from engine_parity.alphas import (
    DEFAULT_SETTINGS, alphas_of_round, brain_settings, load_alphas, normalize_expression, worker_settings,
)


def _write(tmp_path, body: str):
    path = tmp_path / "alphas.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def test_defaults_are_merged_and_overrides_win(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-01, round: 1, expression: "1", settings: {neutralization: none}, isolates: "universe"}
          - {id: R1-04, round: 1, expression: "rank(-returns)", isolates: "mốc"}
    """)
    a, b = load_alphas(path)
    assert a.settings["neutralization"] == "none" and a.settings["truncation"] == 0.08
    assert b.settings == DEFAULT_SETTINGS


def test_duplicate_id_is_an_error(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-01, round: 1, expression: "1", isolates: "a"}
          - {id: R1-01, round: 1, expression: "2", isolates: "b"}
    """)
    with pytest.raises(ValueError, match="R1-01"):
        load_alphas(path)


def test_unknown_setting_key_is_an_error(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-01, round: 1, expression: "1", settings: {neutralisation: none}, isolates: "a"}
    """)
    with pytest.raises(ValueError, match="neutralisation"):
        load_alphas(path)


def test_two_alphas_of_one_round_must_differ_in_expression_or_settings(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-04, round: 1, expression: "rank(-returns)", isolates: "a"}
          - {id: R1-05, round: 1, expression: "rank( -returns )", isolates: "b"}
    """)
    with pytest.raises(ValueError, match="R1-04.*R1-05|R1-05.*R1-04"):
        load_alphas(path)


def test_normalize_expression_ignores_whitespace_comments_and_trailing_semicolon():
    assert normalize_expression("/* note */ rank( -returns ) ;\r\n") == "rank(-returns)"


def test_settings_translate_to_both_sides(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-09, round: 1, expression: "rank(-returns)", settings: {neutralization: sector, decay: 5}, isolates: "a"}
    """)
    (spec,) = load_alphas(path)
    assert worker_settings(spec) == {
        "delay": 1, "decay": 5, "truncation": 0.08, "neutralization": "sector", "pasteurize": "on",
        "nan_handling": "off", "book_size": 20000000.0, "test_period_years": 1, "universe": "TOP3000",
    }
    assert brain_settings(spec) == {
        "region": "USA", "universe": "TOP3000", "delay": 1, "decay": 5, "neutralization": "SECTOR",
        "truncation": 0.08, "pasteurization": "ON", "nanHandling": "OFF", "testPeriod": "P1Y",
    }


def test_round_filter(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R1-01, round: 1, expression: "1", isolates: "a"}
          - {id: R2-01, round: 2, expression: "2", isolates: "b"}
    """)
    assert [a.id for a in alphas_of_round(load_alphas(path), 2)] == ["R2-01"]


def test_brain_expression_is_optional(tmp_path):
    path = _write(tmp_path, """
        alphas:
          - {id: R22-01, round: 22, expression: "rank(total_debt)", brain_expression: "rank(debt)", isolates: "a"}
          - {id: R22-02, round: 22, expression: "rank(close)", isolates: "b"}
    """)
    a, b = load_alphas(path)
    assert a.brain_expression == "rank(debt)" and b.brain_expression is None
