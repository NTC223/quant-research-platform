import json

API = "https://api.worldquantbrain.com"
BRAIN_DEFAULT = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1, "decay": 0,
    "neutralization": "MARKET", "truncation": 0.08, "pasteurization": "ON", "unitHandling": "VERIFY",
    "nanHandling": "OFF", "maxTrade": "OFF", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2019-01-01", "endDate": "2023-12-31", "testPeriod": "P1Y",
}
YEARLY_PROPS = ["year", "pnl", "bookSize", "longCount", "shortCount", "turnover", "sharpe", "returns",
                "drawdown", "margin", "fitness", "stage"]


def _entry(url, body, status=200, method="GET"):
    return {"request": {"url": url, "method": method},
            "response": {"status": status, "content": {"text": json.dumps(body)}}}


def _alpha(brain_id, code, **settings):
    return _entry(f"{API}/alphas/{brain_id}", {
        "id": brain_id, "settings": {**BRAIN_DEFAULT, **settings}, "regular": {"code": code},
        "is": {"sharpe": 1.14, "turnover": 1.3032, "fitness": 0.4, "returns": 0.1633, "drawdown": 0.1247,
               "margin": 0.000251, "longCount": 1570, "shortCount": 1570, "pnl": 8000000, "bookSize": 20000000,
               "startDate": "2019-01-01", "checks": []},
    })


def _pnl(brain_id, records):
    return _entry(f"{API}/alphas/{brain_id}/recordsets/pnl", {"schema": {"name": "pnl"}, "records": records})


def _yearly(brain_id, records):
    return _entry(f"{API}/alphas/{brain_id}/recordsets/yearly-stats",
                  {"schema": {"name": "yearly-stats", "properties": [{"name": n} for n in YEARLY_PROPS]}, "records": records})


def _har(*entries):
    return {"log": {"entries": list(entries)}}
