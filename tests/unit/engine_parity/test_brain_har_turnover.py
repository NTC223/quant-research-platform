import json
from pathlib import Path

from engine_parity.alphas import AlphaSpec, DEFAULT_SETTINGS
from engine_parity.brain_har import parse_har, to_result
from engine_parity.results import AlphaResult, read_result, write_result


def _entry(path, body):
    return {
        "request": {"method": "GET", "url": f"https://api.worldquantbrain.com{path}"},
        "response": {"status": 200, "content": {"text": json.dumps(body)}},
    }


def test_parse_har_keeps_daily_turnover_and_checks():
    har = {
        "log": {
            "entries": [
                _entry(
                    "/alphas/A1",
                    {
                        "id": "A1",
                        "regular": {"code": "1"},
                        "settings": {},
                        "is": {
                            "turnover": 0.005,
                            "checks": [
                                {
                                    "name": "LOW_SUB_UNIVERSE_SHARPE",
                                    "result": "PASS",
                                    "limit": 0.75,
                                    "value": 0.84,
                                }
                            ],
                        },
                    },
                ),
                _entry(
                    "/alphas/A1/recordsets/turnover",
                    {
                        "schema": {
                            "properties": [
                                {"name": "date"},
                                {"name": "turnover", "type": "percent"},
                            ]
                        },
                        "records": [["2019-01-02", 0.5], ["2019-01-03", 0.4]],
                    },
                ),
            ]
        }
    }
    parsed = parse_har(har)
    assert parsed[0]["turnover"] == [["2019-01-02", 0.5], ["2019-01-03", 0.4]]
    assert parsed[0]["is"]["checks"][0]["limit"] == 0.75


def test_to_result_keeps_turnover_and_checks():
    spec = AlphaSpec(id="R16-01", round=16, expression="1", settings=DEFAULT_SETTINGS, isolates="x")
    entry = {
        "brain_id": "A1",
        "turnover": [["2019-01-02", 0.5]],
        "is": {"checks": [{"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS", "limit": 0.75, "value": 0.84}]},
        "settings": {"startDate": "2019-01-01", "endDate": "2023-12-31"},
    }
    res = to_result(spec, entry)
    assert res.turnover_daily == [("2019-01-02", 0.5)]
    assert res.checks == [{"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS", "limit": 0.75, "value": 0.84}]


def test_result_roundtrip_with_and_without_turnover(tmp_path: Path):
    r = AlphaResult(
        "R16-01",
        "brain",
        [("2019-01-02", 1.0)],
        {},
        {},
        {},
        turnover_daily=[("2019-01-02", 0.5)],
        checks=[{"name": "X", "result": "PASS"}],
    )
    write_result(tmp_path, r)
    back = read_result(tmp_path, "brain", "R16-01")
    assert back.turnover_daily == [("2019-01-02", 0.5)]
    assert back.checks == [{"name": "X", "result": "PASS"}]
    (tmp_path / "brain" / "R16-01" / "turnover_daily.csv").unlink()
    (tmp_path / "brain" / "R16-01" / "checks.json").unlink()
    old = read_result(tmp_path, "brain", "R16-01")
    assert old.turnover_daily == [] and old.checks == []
