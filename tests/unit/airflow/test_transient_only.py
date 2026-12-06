import pytest
from airflow.exceptions import AirflowFailException
import psycopg2

from alerting import transient_only


def test_transient_only_re_raises_transient_exception():
    @transient_only
    def flaky_task():
        raise RuntimeError(
            "org.apache.iceberg.exceptions.RuntimeIOException: Failed to open file: "
            "s3://lakehouse/file.avro\n"
            "NoAuthWithAWSException: Credentials requested after provider list was closed"
        )

    with pytest.raises(RuntimeError) as exc_info:
        flaky_task()

    assert "provider list was closed" in str(exc_info.value)


def test_transient_only_re_raises_psycopg2_operational_error():
    @transient_only
    def db_task():
        raise psycopg2.OperationalError("Connection refused")

    with pytest.raises(psycopg2.OperationalError):
        db_task()


def test_transient_only_converts_deterministic_error_to_airflow_fail_exception():
    @transient_only
    def bad_logic_task():
        raise ValueError("Invalid universe parameter: missing required column")

    with pytest.raises(AirflowFailException) as exc_info:
        bad_logic_task()

    assert "Invalid universe parameter" in str(exc_info.value)
    assert type(exc_info.value.__cause__) is ValueError


def test_transient_only_preserves_already_fail_exception():
    @transient_only
    def direct_fail_task():
        raise AirflowFailException("Explicit fail")

    with pytest.raises(AirflowFailException) as exc_info:
        direct_fail_task()

    assert "Explicit fail" in str(exc_info.value)


def test_transient_only_returns_result_on_success():
    @transient_only
    def success_task(x: int) -> int:
        return x * 2

    assert success_task(21) == 42


@pytest.mark.parametrize(
    "exc_to_raise,base_type",
    [
        (OSError("I/O error during read"), OSError),
        (KeyError("missing_field"), KeyError),
        (psycopg2.OperationalError("permission denied for relation"), psycopg2.OperationalError),
    ],
)
def test_transient_only_multiple_inheritance_for_non_transient_exceptions(
    monkeypatch, exc_to_raise, base_type
):
    if isinstance(exc_to_raise, psycopg2.OperationalError):
        monkeypatch.setattr("pipelines.transient.is_transient", lambda _: False)

    @transient_only
    def faulty_task():
        raise exc_to_raise

    with pytest.raises(AirflowFailException) as exc_info:
        faulty_task()

    err = exc_info.value
    assert isinstance(err, AirflowFailException), "Phải là AirflowFailException để Airflow fail ngay"
    assert type(err.__cause__) is base_type, f"Exception gốc ở __cause__ phải là kiểu {base_type.__name__}"
    assert err.__cause__ is exc_to_raise
