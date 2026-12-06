from pipelines.landing.error_classifier import classify_error


def test_429_is_classified_as_quota_exhausted() -> None:
    assert classify_error(429, {"raw_body": "Too Many Requests"}) == "quota_exhausted"


def test_unrecognized_error_body_is_unknown() -> None:
    assert classify_error(502, {"raw_body": "<html>502 Bad Gateway</html>"}) == "unknown"


def test_non_error_status_is_unknown() -> None:
    assert classify_error(200, {"data": []}) == "unknown"
