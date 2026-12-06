import gzip
import http.client
import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from urllib.error import HTTPError, URLError

from pipelines.landing.templating import render_mapping


@dataclass(frozen=True)
class PreparedRequest:
    url: str
    params: dict[str, Any]
    safe_params: dict[str, Any]


@dataclass(frozen=True)
class ApiResponse:
    status: int
    payload: Any
    error: str | None = None
    size_bytes: int = 0

def apply_query_param_auth(
    params: dict[str, Any],
    auth_config: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    if auth_config.get("type") != "query_param":
        return params, params

    param_name = auth_config["param_name"]
    env_var = auth_config["env_var"]
    api_key = os.getenv(env_var)

    if not api_key:
        raise RuntimeError(f"Missing required environment variable: {env_var}")

    authed_params = {
        **params,
        param_name: api_key,
    }

    safe_params = {
        **params,
        param_name: "***",
    }

    return authed_params, safe_params

def apply_header_auth(auth_config: dict[str, Any]) -> dict[str, str]:
    if auth_config.get("type") != "header":
        return {}
    pairs = auth_config.get("headers") or [{"header_name": auth_config["header_name"], "env_var": auth_config["env_var"]}]
    headers: dict[str, str] = {}
    for pair in pairs:
        api_key = os.getenv(pair["env_var"])
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {pair['env_var']}")
        headers[pair["header_name"]] = api_key
    return headers

def prepare_request(
    source_config: dict[str, Any],
    endpoint_config: dict[str, Any],
    values: dict[str, Any],
) -> PreparedRequest:
    base_url = source_config["base_url"].rstrip("/")
    path = endpoint_config["path"]
    params = render_mapping(endpoint_config.get("params", {}), values)

    authed_params, safe_params = apply_query_param_auth(
        params=params,
        auth_config=source_config.get("auth", {}),
    )

    url = f"{base_url}{path}?{urlencode(authed_params)}"

    return PreparedRequest(
        url=url,
        params=authed_params,
        safe_params=safe_params,
    )


def _decode_wire_body(raw: bytes, headers: Any) -> bytes:
    if (headers.get("Content-Encoding") or "").lower() == "gzip":
        return gzip.decompress(raw)
    return raw


def fetch_json(
    url: str,
    timeout_seconds: int,
    method: str = "GET",
    body: Any = None,
    headers: dict[str, str] | None = None,
) -> ApiResponse:
    request_headers = {"Accept": "application/json", "Accept-Encoding": "gzip"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})
    request = Request(url, data=data, headers=request_headers, method=method)

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read()
            body = _decode_wire_body(raw, response.headers)
            return ApiResponse(
                status=response.status,
                payload=json.loads(body.decode("utf-8")),
                size_bytes=len(raw),
            )

    except HTTPError as error:
        raw = error.read()
        body = _decode_wire_body(raw, error.headers)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {"raw_body": body.decode("utf-8", errors="replace")}
        return ApiResponse(status=error.code, payload=payload, error=str(error), size_bytes=len(raw))

    except URLError as error:
        return ApiResponse(status=0, payload={"error": str(error)}, error=str(error))


@dataclass(frozen=True)
class RetryDecision:
    retry: bool
    wait_seconds: float


def retry_decision(
    response: ApiResponse,
    attempt: int,
    backoff_factor: float,
    rate_limit_backoff_seconds: float,
) -> RetryDecision:
    if response.status == 429:
        return RetryDecision(retry=True, wait_seconds=float(rate_limit_backoff_seconds))
    if response.status == 0 or 500 <= response.status < 600:
        return RetryDecision(retry=True, wait_seconds=float(backoff_factor) ** attempt)
    return RetryDecision(retry=False, wait_seconds=0.0)


@dataclass(frozen=True)
class DownloadResult:
    status: int
    size_bytes: int
    error_body: str | None = None


class _NoAutoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_REDIRECT_CODES = {301, 302, 303, 307, 308}


def download_to_file(
    url: str,
    dest_path: str,
    timeout_seconds: int,
    headers: dict[str, str] | None = None,
    max_redirects: int = 3,
) -> DownloadResult:
    opener = build_opener(_NoAutoRedirect)
    current_url = url
    current_headers = dict(headers or {})
    for _ in range(max_redirects + 1):
        request = Request(current_url, headers=current_headers, method="GET")
        try:
            with opener.open(request, timeout=timeout_seconds) as response:
                size = 0
                with open(dest_path, "wb") as output:
                    while chunk := response.read(1 << 20):
                        output.write(chunk)
                        size += len(chunk)
                resp_headers = getattr(response, "headers", None)
                content_length_val = None
                content_encoding_val = None
                if resp_headers is not None and hasattr(resp_headers, "get"):
                    content_length_val = resp_headers.get("Content-Length")
                    content_encoding_val = resp_headers.get("Content-Encoding")
                if not content_encoding_val and content_length_val is not None:
                    try:
                        expected = int(content_length_val)
                    except (ValueError, TypeError):
                        expected = None
                    if expected is not None and size != expected:
                        return DownloadResult(
                            status=0,
                            size_bytes=size,
                            error_body=f"truncated body: got {size} of {expected} bytes",
                        )
                return DownloadResult(status=response.status, size_bytes=size)
        except HTTPError as error:
            location = error.headers.get("Location") if error.headers else None
            if error.code in _REDIRECT_CODES and location:
                current_url = urljoin(current_url, location)
                current_headers = {}
                continue
            body = error.read(2000).decode("utf-8", errors="replace")
            return DownloadResult(status=error.code, size_bytes=0, error_body=body)
        except URLError as error:
            return DownloadResult(status=0, size_bytes=0, error_body=str(error))
        except (http.client.IncompleteRead, OSError) as error:
            return DownloadResult(status=0, size_bytes=0, error_body=str(error))
    return DownloadResult(status=0, size_bytes=0, error_body=f"too many redirects (> {max_redirects})")

