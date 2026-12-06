import io
import socket
import threading
from email.message import Message
from urllib.error import HTTPError, URLError

import pipelines.landing.http_client as http_client
from pipelines.landing.http_client import download_to_file


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def headers_with(**values: str) -> Message:
    message = Message()
    for name, value in values.items():
        message[name] = value
    return message


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def install(monkeypatch, outcomes) -> FakeOpener:
    opener = FakeOpener(outcomes)
    monkeypatch.setattr(http_client, "build_opener", lambda *handlers: opener)
    return opener


def test_writes_the_body_to_disk(tmp_path, monkeypatch) -> None:
    install(monkeypatch, [FakeResponse(b"ticker\nZZA\n")])
    dest = tmp_path / "out.csv"

    result = download_to_file("https://api.example/data/x", str(dest), timeout_seconds=5)

    assert result.status == 200
    assert result.size_bytes == 11
    assert dest.read_bytes() == b"ticker\nZZA\n"


def test_follows_a_redirect_without_forwarding_the_api_key(tmp_path, monkeypatch) -> None:
    redirect = HTTPError(
        "https://api.example/data/x", 302, "Found",
        headers_with(Location="https://files.example/x.zip?sig=abc"), io.BytesIO(b""),
    )
    opener = install(monkeypatch, [redirect, FakeResponse(b"PK")])

    result = download_to_file(
        "https://api.example/data/x", str(tmp_path / "x.zip"), timeout_seconds=5,
        headers={"x-api-key": "secret"},
    )

    assert result.status == 200
    first, second = opener.requests
    assert first.get_header("X-api-key") == "secret"
    assert second.full_url == "https://files.example/x.zip?sig=abc"
    assert second.header_items() == []


def test_non_2xx_returns_the_status_and_a_body_excerpt(tmp_path, monkeypatch) -> None:
    error = HTTPError(
        "https://api.example/data/x", 403, "Forbidden", headers_with(),
        io.BytesIO(b'{"error":"Exceeds free tier"}'),
    )
    install(monkeypatch, [error])
    dest = tmp_path / "x.zip"

    result = download_to_file("https://api.example/data/x", str(dest), timeout_seconds=5)

    assert result.status == 403
    assert "Exceeds free tier" in result.error_body
    assert not dest.exists()


def test_transport_error_becomes_status_zero(tmp_path, monkeypatch) -> None:
    install(monkeypatch, [URLError("connection reset")])

    result = download_to_file("https://api.example/data/x", str(tmp_path / "x"), timeout_seconds=5)

    assert result.status == 0
    assert "connection reset" in result.error_body


def test_redirect_loop_gives_up(tmp_path, monkeypatch) -> None:
    def redirect():
        return HTTPError("https://a.example/x", 302, "Found", headers_with(Location="https://a.example/x"), io.BytesIO(b""))

    install(monkeypatch, [redirect() for _ in range(5)])

    result = download_to_file("https://a.example/x", str(tmp_path / "x"), timeout_seconds=5, max_redirects=3)

    assert result.status == 0
    assert "too many redirects" in result.error_body


def _run_single_request_server(response_bytes: bytes) -> tuple[str, threading.Thread]:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def _serve():
        try:
            conn, _ = server.accept()
            try:
                conn.recv(4096)
                conn.sendall(response_bytes)
            finally:
                conn.close()
        except OSError:
            pass
        finally:
            server.close()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{port}/", thread


def test_truncated_content_length_body_is_a_transport_error(tmp_path) -> None:
    url, thread = _run_single_request_server(
        b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n" + b"x" * 21
    )
    dest = tmp_path / "truncated.bin"
    result = download_to_file(url, str(dest), timeout_seconds=5)
    thread.join(timeout=2)

    assert result.status == 0
    assert result.error_body is not None and "truncated" in result.error_body


def test_truncated_chunked_body_is_a_transport_error(tmp_path) -> None:
    url, thread = _run_single_request_server(
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n5\r\nhello\r\n"
    )
    dest = tmp_path / "chunked.bin"
    result = download_to_file(url, str(dest), timeout_seconds=5)
    thread.join(timeout=2)

    assert result.status == 0


def test_complete_content_length_body_is_ok(tmp_path) -> None:
    payload = b"complete content data\n"
    header = f"HTTP/1.1 200 OK\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode("utf-8")
    url, thread = _run_single_request_server(header + payload)
    dest = tmp_path / "complete.bin"
    result = download_to_file(url, str(dest), timeout_seconds=5)
    thread.join(timeout=2)

    assert result.status == 200
    assert result.size_bytes == len(payload)
    assert dest.read_bytes() == payload

