from __future__ import annotations

import base64
import json
import re
from urllib.parse import urlparse
from typing import Any

from engine_parity.alphas import AlphaSpec, brain_settings, normalize_expression
from engine_parity.results import AlphaResult

EXPECTED_WINDOW = ("2019-01-01", "2023-12-31")

ALPHA_PATH_RE = re.compile(r"^/alphas/([^/?]+)$")
PNL_PATH_RE = re.compile(r"^/alphas/([^/?]+)/recordsets/pnl$")
YEARLY_PATH_RE = re.compile(r"^/alphas/([^/?]+)/recordsets/yearly-stats$")
TURNOVER_PATH_RE = re.compile(r"^/alphas/([^/?]+)/recordsets/turnover$")


class HarMismatch(Exception):
    pass


def parse_har(har: dict[str, Any]) -> list[dict[str, Any]]:
    alphas_data: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    entries = har.get("log", {}).get("entries", [])
    for entry in entries:
        req = entry.get("request", {})
        resp = entry.get("response", {})

        if req.get("method") != "GET":
            continue
        if resp.get("status") != 200:
            continue

        url = req.get("url", "")
        parsed_url = urlparse(url)
        if parsed_url.netloc != "api.worldquantbrain.com":
            continue

        path = parsed_url.path
        m_alpha = ALPHA_PATH_RE.match(path)
        m_pnl = PNL_PATH_RE.match(path)
        m_yearly = YEARLY_PATH_RE.match(path)
        m_turnover = TURNOVER_PATH_RE.match(path)

        if not (m_alpha or m_pnl or m_yearly or m_turnover):
            continue

        content = resp.get("content", {})
        text = content.get("text")
        if not text:
            continue

        if content.get("encoding") == "base64":
            try:
                text = base64.b64decode(text).decode("utf-8")
            except Exception:
                continue

        try:
            body = json.loads(text)
        except Exception:
            continue

        if m_alpha:
            brain_id = m_alpha.group(1)
            if brain_id not in alphas_data:
                alphas_data[brain_id] = {}
                order.append(brain_id)
            alphas_data[brain_id]["info"] = body

        elif m_pnl:
            brain_id = m_pnl.group(1)
            if brain_id not in alphas_data:
                alphas_data[brain_id] = {}
                order.append(brain_id)
            alphas_data[brain_id]["pnl"] = body.get("records")

        elif m_turnover:
            brain_id = m_turnover.group(1)
            if brain_id not in alphas_data:
                alphas_data[brain_id] = {}
                order.append(brain_id)
            alphas_data[brain_id]["turnover"] = body.get("records")

        elif m_yearly:
            brain_id = m_yearly.group(1)
            if brain_id not in alphas_data:
                alphas_data[brain_id] = {}
                order.append(brain_id)
            properties = [p.get("name") for p in body.get("schema", {}).get("properties", [])]
            records = body.get("records", [])
            alphas_data[brain_id]["yearly"] = {
                "properties": properties,
                "records": records,
            }

    parsed: list[dict[str, Any]] = []
    for brain_id in order:
        item = alphas_data[brain_id]
        if "info" not in item:
            continue

        info = item["info"]
        parsed.append({
            "brain_id": brain_id,
            "code": info.get("regular", {}).get("code", ""),
            "settings": info.get("settings", {}),
            "is": info.get("is", {}),
            "pnl": item.get("pnl"),
            "turnover": item.get("turnover"),
            "yearly": item.get("yearly"),
        })

    return parsed


def match_alphas(parsed: list[dict[str, Any]], specs: list[AlphaSpec]) -> dict[str, dict[str, Any]]:
    matched: dict[str, dict[str, Any]] = {}

    for entry in parsed:
        settings = entry.get("settings", {})
        start_date = settings.get("startDate")
        end_date = settings.get("endDate")
        if start_date != EXPECTED_WINDOW[0]:
            raise HarMismatch(
                f"Alpha {entry['brain_id']} có startDate={start_date} lệch kỳ vọng {EXPECTED_WINDOW[0]}"
            )
        if end_date != EXPECTED_WINDOW[1]:
            raise HarMismatch(
                f"Alpha {entry['brain_id']} có endDate={end_date} lệch kỳ vọng {EXPECTED_WINDOW[1]}"
            )

        entry_code = entry.get("code", "")
        norm_code = normalize_expression(entry_code)

        candidate_specs = [
            s for s in specs
            if normalize_expression(s.brain_expression or s.expression) == norm_code
        ]
        if not candidate_specs:
            raise HarMismatch(
                f"Alpha trong HAR ({entry['brain_id']}) có biểu thức không thuộc sổ alpha: {entry_code}"
            )

        exact_match = None
        for s in candidate_specs:
            bs = brain_settings(s)
            if all(settings.get(k) == v for k, v in bs.items()):
                exact_match = s
                break

        if exact_match is None:
            closest_spec = min(
                candidate_specs,
                key=lambda s: (
                    sum(1 for k, v in brain_settings(s).items() if settings.get(k) != v),
                    s.id,
                ),
            )
            bs = brain_settings(closest_spec)
            diffs = [
                f"{k}: HAR={settings.get(k)} sổ={v}"
                for k, v in bs.items()
                if settings.get(k) != v
            ]
            raise HarMismatch(
                f"Alpha {closest_spec.id} (HAR id={entry['brain_id']}) lệch thiết lập: {', '.join(diffs)}"
            )

        matched[exact_match.id] = entry

    return matched


def to_result(spec: AlphaSpec, entry: dict[str, Any]) -> AlphaResult:
    daily: list[tuple[str, float]] = []
    pnl_records = entry.get("pnl")
    has_daily = False
    if pnl_records:
        has_daily = True
        prev = 0.0
        for row in pnl_records:
            d = str(row[0])
            cum = float(row[1])
            daily.append((d, cum - prev))
            prev = cum

    yearly: dict[int, dict[str, Any]] = {}
    yearly_data = entry.get("yearly")
    if yearly_data:
        props = yearly_data.get("properties", [])
        records = yearly_data.get("records", [])
        for row in records:
            row_dict = dict(zip(props, row))
            year = int(row_dict["year"])
            yearly[year] = {
                "sharpe": float(row_dict["sharpe"]),
                "turnover": float(row_dict["turnover"]),
                "returns": float(row_dict["returns"]),
                "drawdown": float(row_dict["drawdown"]),
                "margin": float(row_dict["margin"]),
                "fitness": float(row_dict["fitness"]),
                "long_count": int(row_dict["longCount"]),
                "short_count": int(row_dict["shortCount"]),
                "pnl": float(row_dict["pnl"]),
            }

    is_data = entry.get("is", {})
    summary: dict[str, Any] = {}
    for k, v in is_data.items():
        if k == "checks":
            continue
        if k == "longCount":
            summary["long_count"] = v
        elif k == "shortCount":
            summary["short_count"] = v
        else:
            summary[k] = v

    provenance = {
        "brain_id": entry["brain_id"],
        "has_daily": has_daily,
        "window": [
            entry.get("settings", {}).get("startDate", EXPECTED_WINDOW[0]),
            entry.get("settings", {}).get("endDate", EXPECTED_WINDOW[1]),
        ],
        "settings": dict(entry.get("settings", {})),
    }

    turnover_records = entry.get("turnover") or []
    turnover_daily = [(str(d), float(v)) for d, v in turnover_records if v is not None]
    checks = list((entry.get("is") or {}).get("checks") or [])

    return AlphaResult(
        alpha_id=spec.id,
        side="brain",
        daily=daily,
        yearly=yearly,
        summary=summary,
        provenance=provenance,
        turnover_daily=turnover_daily,
        checks=checks,
    )
