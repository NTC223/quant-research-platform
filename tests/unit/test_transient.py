import pytest
import psycopg2

from pipelines.transient import is_transient, TRANSIENT_PATTERNS

REAL_INCIDENT_ERROR_0311 = (
    "org.apache.iceberg.exceptions.RuntimeIOException: Failed to open file: "
    "s3://lakehouse/warehouse/raw.db/raw_load_log/metadata/x-m0.avro\n"
    "java.nio.file.AccessDeniedException: ... NoAuthWithAWSException: Credentials requested after provider list was closed"
)


def test_transient_patterns_defined():
    expected = (
        "provider list was closed",
        "NoAuthWithAWSException",
        "Failed to open file",
        "SocketTimeoutException",
        "Connection reset",
        "Connection refused",
        "TTransportException",
        "SlowDown",
        "503 Service Unavailable",
        "Read timed out",
        "EndpointConnectionError",
        "psycopg2.OperationalError",
    )
    for pat in expected:
        assert pat in TRANSIENT_PATTERNS, f"Mẫu '{pat}' thiếu trong TRANSIENT_PATTERNS"


def test_real_incident_0311_error_string():
    assert is_transient(REAL_INCIDENT_ERROR_0311) is True


def test_real_incident_0311_wrapped_in_two_exceptions():
    root = RuntimeError(REAL_INCIDENT_ERROR_0311)
    middle = Exception("Spark thriftserver error")
    middle.__cause__ = root
    top = RuntimeError("dbt incremental standardize failed")
    top.__cause__ = middle

    assert is_transient(top) is True


def test_psycopg2_operational_error():
    err = psycopg2.OperationalError("could not connect to server: Connection refused")
    assert is_transient(err) is True


@pytest.mark.parametrize(
    "pattern",
    [
        "provider list was closed",
        "NoAuthWithAWSException",
        "Failed to open file: s3://lakehouse/file.parquet",
        "java.net.SocketTimeoutException: Read timed out",
        "Connection reset by peer",
        "Connection refused",
        "org.apache.thrift.transport.TTransportException",
        "SlowDown: Please reduce your request rate",
        "HTTP 503 Service Unavailable",
        "Read timed out.",
        "botocore.exceptions.EndpointConnectionError: Could not connect to the endpoint URL",
    ],
)
def test_transient_patterns_match(pattern):
    assert is_transient(pattern) is True
    assert is_transient(Exception(f"Error: {pattern}")) is True


@pytest.mark.parametrize(
    "non_transient",
    [
        AssertionError("assert 1 == 0"),
        "Compilation Error: Model 'std_foo' depends on unknown source",
        "Got 3 results, configured to fail if != 0",
        ValueError("Invalid universe parameter"),
        KeyError("run_date"),
        "FAIL 1 assert_macro_observation_has_fred_load",
    ],
)
def test_deterministic_errors_are_not_transient(non_transient):
    assert is_transient(non_transient) is False
