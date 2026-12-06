import json
import socket
from typing import Any, Protocol
import urllib.request


class Http(Protocol):
    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        ...

    def post_json(self, url: str, body: str, headers: dict[str, str] | None = None) -> Any:
        ...

    def tcp_open(self, host: str, port: int) -> bool:
        ...


class UrllibHttp:
    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        req = urllib.request.Request(url, headers=headers or {}, method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)

    def post_json(self, url: str, body: str, headers: dict[str, str] | None = None) -> Any:
        raw_bytes = body.encode("utf-8")
        h = dict(headers or {})
        if "Content-Type" not in h:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=raw_bytes, headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)

    def tcp_open(self, host: str, port: int) -> bool:
        try:
            with socket.create_connection((host, port), timeout=self.timeout):
                return True
        except (OSError, TimeoutError):
            return False
