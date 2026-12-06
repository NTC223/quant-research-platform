from __future__ import annotations

import os
from typing import Any

ALERT_TO_ENV = "ALERT_EMAIL_TO"
ALERT_FALLBACK_ENVS = ("AIRFLOW__SMTP__SMTP_MAIL_FROM", "AIRFLOW__SMTP__SMTP_USER", "SMTP_USER")


def _attr(context: dict[str, Any], name: str, default: str = "unknown") -> str:
    task_instance = context.get("task_instance")
    value = getattr(task_instance, name, None) if task_instance is not None else None
    return str(value) if value is not None else default


def format_failure_subject(context: dict[str, Any]) -> str:
    return f"[Airflow ĐỎ] {_attr(context, 'dag_id')} / {_attr(context, 'task_id')}"


def format_failure_message(context: dict[str, Any]) -> str:
    exception = context.get("exception")
    lines = [
        f"DAG:       {_attr(context, 'dag_id')}",
        f"Task:      {_attr(context, 'task_id')}",
        f"Run:       {context.get('run_id', 'unknown')}",
        f"Try:       {_attr(context, 'try_number')}",
        f"Lỗi:       {exception if exception is not None else '(task bị kill -- timeout hoặc zombie, không có exception)'}",
        f"Log:       {_attr(context, 'log_url', default='(không có)')}",
        "",
        "Kiểm tra trước khi tin rằng dữ liệu vẫn tốt:",
        "  - mart engine đọc có tiến ngày không (curated_fields_price_daily)",
        "  - data_build_id mới nhất có được đóng dấu đủ các mart không",
    ]
    return "\n".join(lines)


def resolve_alert_recipient(env: dict[str, str]) -> str | None:
    for name in (ALERT_TO_ENV, *ALERT_FALLBACK_ENVS):
        value = env.get(name)
        if value:
            return value
    return None


def failure_callback(context: dict[str, Any]) -> None:
    from airflow.providers.smtp.notifications.smtp import send_smtp_notification

    to = resolve_alert_recipient(os.environ)
    if not to:
        return

    notifier = send_smtp_notification(
        to=to,
        subject=format_failure_subject(context),
        html_content=f"<pre>{format_failure_message(context)}</pre>",
    )
    notifier(context)
