from __future__ import annotations

PRE_DAG_SETTINGS: tuple[str, ...] = ("pasteurize", "universe", "nan_handling")


def partition_key(settings: dict) -> tuple:
    return tuple(settings[name] for name in PRE_DAG_SETTINGS)


def partition_pool(alphas: dict[str, dict]) -> dict[tuple, dict[str, dict]]:
    groups: dict[tuple, dict[str, dict]] = {}
    for alpha_id, settings in alphas.items():
        groups.setdefault(partition_key(settings), {})[alpha_id] = settings
    return groups
