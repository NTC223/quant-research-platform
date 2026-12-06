from packages.common.airflow_alerts import format_failure_message, format_failure_subject


class FakeTaskInstance:
    def __init__(self, dag_id="market_data_modeling", task_id="dbt_build_curated", try_number=1):
        self.dag_id = dag_id
        self.task_id = task_id
        self.try_number = try_number
        self.log_url = "http://airflow.local/log?dag_id=market_data_modeling"


def _context(**overrides):
    context = {
        "task_instance": FakeTaskInstance(),
        "run_id": "manual__2026-09-15T08:00:02+00:00",
        "exception": ValueError("dbt exited 1"),
    }
    context.update(overrides)
    return context


def test_subject_names_the_dag_and_task():
    subject = format_failure_subject(_context())

    assert "market_data_modeling" in subject
    assert "dbt_build_curated" in subject


def test_body_carries_run_id_exception_and_log_url():
    body = format_failure_message(_context())

    assert "manual__2026-09-15T08:00:02+00:00" in body
    assert "dbt exited 1" in body
    assert "http://airflow.local/log?dag_id=market_data_modeling" in body


def test_body_survives_a_context_without_an_exception():
    context = _context()
    del context["exception"]

    body = format_failure_message(context)

    assert "market_data_modeling" in body


def test_body_survives_a_context_without_a_task_instance():
    body = format_failure_message({"run_id": "scheduled__2026-09-15"})

    assert "scheduled__2026-09-15" in body


def test_recipient_prefers_the_explicit_address():
    from packages.common.airflow_alerts import resolve_alert_recipient

    env = {"ALERT_EMAIL_TO": "quant@example.com", "AIRFLOW__SMTP__SMTP_USER": "bot@example.com"}

    assert resolve_alert_recipient(env) == "quant@example.com"


def test_recipient_falls_back_to_the_smtp_account():
    from packages.common.airflow_alerts import resolve_alert_recipient

    env = {"AIRFLOW__SMTP__SMTP_MAIL_FROM": "", "AIRFLOW__SMTP__SMTP_USER": "bot@example.com"}

    assert resolve_alert_recipient(env) == "bot@example.com"


def test_no_recipient_configured_is_silent_not_an_error():
    from packages.common.airflow_alerts import resolve_alert_recipient

    assert resolve_alert_recipient({}) is None
