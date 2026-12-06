import os

from lakehouse_power.components import COMPONENTS

__all__ = ["ensure_awake", "wake_cmd"]


def wake_cmd(component: str) -> str:
    if component not in COMPONENTS:
        raise ValueError(f"Unknown component: {component}. Expected one of {list(COMPONENTS.keys())}")
    return f"python -m lakehouse_power wake {component} && "


def ensure_awake(component: str) -> None:
    if os.environ.get("LAKEHOUSE_POWER_ENABLED") != "1":
        return

    if component not in COMPONENTS:
        raise ValueError(f"Unknown component: {component}. Expected one of {list(COMPONENTS.keys())}")

    from lakehouse_power.kube import Kube
    from lakehouse_power.http import UrllibHttp
    from lakehouse_power.power import wake

    timeout_s = int(os.environ.get("WAKE_TIMEOUT_SECONDS", "300"))
    wake(component, Kube(), UrllibHttp(), timeout_s=timeout_s)
