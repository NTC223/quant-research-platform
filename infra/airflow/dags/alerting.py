from __future__ import annotations

import datetime as dt
import functools
from typing import Any


def failure_callback(context: dict[str, Any]) -> None:
    try:
        from packages.common.airflow_alerts import failure_callback as send

        send(context)
    except Exception as exc:  # noqa: BLE001 -- xem docstring
        print(f"[alerting] không gửi được cảnh báo: {type(exc).__name__}: {exc}")


def default_args(timeout_minutes: int, retries: int = 0) -> dict[str, Any]:
    return {
        "on_failure_callback": failure_callback,
        "execution_timeout": dt.timedelta(minutes=timeout_minutes),
        "retries": retries,
    }


class _TransientWrapper:
    def __init__(self, fn: Any):
        self.fn = fn
        functools.update_wrapper(self, fn)

    @property
    def __globals__(self) -> dict[str, Any]:
        return self.fn.__globals__

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return self.fn(*args, **kwargs)
        except Exception as exc:
            try:
                from airflow.exceptions import AirflowFailException
            except ImportError:
                from airflow.sdk.exceptions import AirflowFailException
            from pipelines.transient import is_transient

            if isinstance(exc, AirflowFailException):
                raise
            if is_transient(exc):
                raise

            raise AirflowFailException(f"{type(exc).__name__}: {exc}") from exc


def transient_only(fn: Any) -> Any:
    return _TransientWrapper(fn)

