import gzip
import json
from email.message import Message
from urllib.error import HTTPError

import pytest

from pipelines.landing import http_client
from pipelines.landing.http_client import apply_header_auth, fetch_json

PAYLOAD = [{"symbol": "AAPL", "close": 262.82} for _ in range(200)]
PLAIN = json.dumps(PAYLOAD).encode()
GZIPPED = gzip.compress(PLAIN)


class _FakeResponse:
    def __init__(self, body: bytes, encoding: str | None, status: int = 200) -> None:
        self._body = body
        self.status = status
        self.headers = Message()
        if encoding:
            self.headers["Content-Encoding"] = encoding

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _capture(monkeypatch, body: bytes, encoding: str | None) -> list:
    seen: list = []

    def fake_urlopen(request, timeout):
        seen.append(request)
        return _FakeResponse(body, encoding)

    monkeypatch.setattr(http_client, "urlopen", fake_urlopen)
    return seen


def test_fetch_json_asks_for_gzip(monkeypatch) -> None:
    seen = _capture(monkeypatch, GZIPPED, "gzip")

    fetch_json("https://example.test/x", timeout_seconds=5)

    assert "gzip" in (seen[0].get_header("Accept-encoding") or "")


def test_fetch_json_decodes_a_gzip_response(monkeypatch) -> None:
    _capture(monkeypatch, GZIPPED, "gzip")

    response = fetch_json("https://example.test/x", timeout_seconds=5)

    assert response.status == 200
    assert response.payload == PAYLOAD


def test_fetch_json_counts_wire_bytes_not_decoded_bytes(monkeypatch) -> None:
    _capture(monkeypatch, GZIPPED, "gzip")

    response = fetch_json("https://example.test/x", timeout_seconds=5)

    assert response.size_bytes == len(GZIPPED)
    assert response.size_bytes < len(PLAIN)


def test_fetch_json_still_reads_an_uncompressed_response(monkeypatch) -> None:
    _capture(monkeypatch, PLAIN, None)

    response = fetch_json("https://example.test/x", timeout_seconds=5)

    assert response.payload == PAYLOAD
    assert response.size_bytes == len(PLAIN)


def test_fetch_json_decodes_a_gzip_error_body(monkeypatch) -> None:
    body = gzip.compress(json.dumps({"Error Message": "paid plan required"}).encode())
    headers = Message()
    headers["Content-Encoding"] = "gzip"

    def fake_urlopen(request, timeout):
        raise HTTPError("https://example.test/x", 402, "Payment Required", headers, None)

    monkeypatch.setattr(http_client, "urlopen", fake_urlopen)
    monkeypatch.setattr(HTTPError, "read", lambda self: body, raising=False)

    response = fetch_json("https://example.test/x", timeout_seconds=5)

    assert response.status == 402
    assert response.payload == {"Error Message": "paid plan required"}
    assert response.size_bytes == len(body)


def test_apply_header_auth_reads_the_env_var(monkeypatch) -> None:
    monkeypatch.setenv("SHARADAR_API_KEY", "secret-key")
    headers = apply_header_auth({"type": "header", "header_name": "x-api-key",
                                 "env_var": "SHARADAR_API_KEY"})
    assert headers == {"x-api-key": "secret-key"}


def test_apply_header_auth_reads_multiple_headers(monkeypatch) -> None:
    monkeypatch.setenv("APCA_API_KEY_ID", "key-id-123")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret-456")
    headers = apply_header_auth({
        "type": "header",
        "headers": [
            {"header_name": "APCA-API-KEY-ID", "env_var": "APCA_API_KEY_ID"},
            {"header_name": "APCA-API-SECRET-KEY", "env_var": "APCA_API_SECRET_KEY"},
        ],
    })
    assert headers == {
        "APCA-API-KEY-ID": "key-id-123",
        "APCA-API-SECRET-KEY": "secret-456",
    }


def test_apply_header_auth_fails_loudly_when_env_var_missing(monkeypatch) -> None:
    monkeypatch.delenv("SHARADAR_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SHARADAR_API_KEY"):
        apply_header_auth({"type": "header", "header_name": "x-api-key",
                           "env_var": "SHARADAR_API_KEY"})


def test_apply_header_auth_fails_loudly_when_second_env_var_missing(monkeypatch) -> None:
    monkeypatch.setenv("APCA_API_KEY_ID", "key-id-123")
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="APCA_API_SECRET_KEY"):
        apply_header_auth({
            "type": "header",
            "headers": [
                {"header_name": "APCA-API-KEY-ID", "env_var": "APCA_API_KEY_ID"},
                {"header_name": "APCA-API-SECRET-KEY", "env_var": "APCA_API_SECRET_KEY"},
            ],
        })


def test_fetch_json_posts_a_json_body(monkeypatch) -> None:
    seen: list = []

    def fake_urlopen(request, timeout):
        seen.append(request)
        return _FakeResponse(json.dumps([{"data": []}]).encode(), None)

    monkeypatch.setattr(http_client, "urlopen", fake_urlopen)

    fetch_json("https://example.test/v3/mapping", timeout_seconds=5, method="POST",
               body=[{"idType": "ID_ISIN", "idValue": "US0378331005"}],
               headers={"X-API-KEY": "k"})

    request = seen[0]
    assert request.get_method() == "POST"
    assert json.loads(request.data.decode()) == [{"idType": "ID_ISIN", "idValue": "US0378331005"}]
    assert request.get_header("X-api-key") == "k"
    assert request.get_header("Content-type") == "application/json"
