from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

import yaml

DEFAULT_SETTINGS: dict[str, Any] = {
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 0,
    "neutralization": "market",
    "truncation": 0.08,
    "pasteurize": "on",
    "nan_handling": "off",
    "test_period_years": 1,
    "book_size": 20000000.0,
}


@dataclass(frozen=True)
class AlphaSpec:
    id: str
    round: int
    expression: str
    settings: dict
    isolates: str
    brain_expression: str | None = None


def normalize_expression(code: str) -> str:
    cleaned = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL).strip()
    cleaned = re.sub(r";+\s*$", "", cleaned)
    cleaned = re.sub(r"\s+", "", cleaned)
    return cleaned


def worker_settings(spec: AlphaSpec) -> dict[str, Any]:
    return {
        "delay": spec.settings["delay"],
        "decay": spec.settings["decay"],
        "truncation": spec.settings["truncation"],
        "neutralization": spec.settings["neutralization"],
        "pasteurize": spec.settings["pasteurize"],
        "nan_handling": spec.settings["nan_handling"],
        "book_size": spec.settings["book_size"],
        "test_period_years": spec.settings["test_period_years"],
        "universe": spec.settings["universe"],
    }


def brain_settings(spec: AlphaSpec) -> dict[str, Any]:
    return {
        "region": spec.settings["region"],
        "universe": spec.settings["universe"],
        "delay": spec.settings["delay"],
        "decay": spec.settings["decay"],
        "neutralization": str(spec.settings["neutralization"]).upper(),
        "truncation": spec.settings["truncation"],
        "pasteurization": str(spec.settings["pasteurize"]).upper(),
        "nanHandling": str(spec.settings["nan_handling"]).upper(),
        "testPeriod": f"P{spec.settings['test_period_years']}Y",
    }


def load_alphas(path: str | Path) -> list[AlphaSpec]:
    p = Path(path)
    with open(p, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    raw_alphas = data.get("alphas", []) if data else []

    seen_ids: set[str] = set()
    seen_combos: dict[tuple[int, str, tuple], str] = {}
    result: list[AlphaSpec] = []

    for item in raw_alphas:
        item_id = str(item.get("id"))
        if item_id in seen_ids:
            raise ValueError(f"Duplicate id {item_id}")
        seen_ids.add(item_id)

        round_num = int(item["round"])
        expression = str(item["expression"])
        isolates = str(item["isolates"])

        user_settings = item.get("settings") or {}
        unknown = set(user_settings.keys()) - set(DEFAULT_SETTINGS.keys())
        if unknown:
            raise ValueError(f"{item_id}: khoá thiết lập lạ {sorted(unknown)}")

        merged = {**DEFAULT_SETTINGS, **user_settings}

        norm_expr = normalize_expression(expression)
        combo_key = (round_num, norm_expr, tuple(sorted(merged.items())))
        if combo_key in seen_combos:
            prev_id = seen_combos[combo_key]
            raise ValueError(
                f"Two alphas in round {round_num} have identical expression and settings: {prev_id} and {item_id}"
            )
        seen_combos[combo_key] = item_id

        result.append(
            AlphaSpec(
                id=item_id,
                round=round_num,
                expression=expression,
                settings=merged,
                isolates=isolates,
                brain_expression=str(item["brain_expression"]) if item.get("brain_expression") else None,
            )
        )
    return result


def alphas_of_round(alphas: list[AlphaSpec], round: int) -> list[AlphaSpec]:
    return [a for a in alphas if a.round == round]
