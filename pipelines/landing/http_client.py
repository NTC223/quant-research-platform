from dataclasses import dataclass
from typing import Any
import gzip
import json
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
import os
from pipelines.landing.templating import render_mapping

@dataclass(frozen=True)
class ApiResponse:
    status: int
    payload: Any
    error: str | None = None
    size_bytes: int = 0

@dataclass(frozen=True)
class RetryDecision:
    retry: bool
    wait_seconds: float

def retry_decision(
    response: ApiResponse,
    attempt: int,
    backoff_factor: float,
    rate_limit_backoff_seconds: float
) -> RetryDecision:
    if response.status == 429:
        return RetryDecision(retry=True, wait_seconds=float(rate_limit_backoff_seconds))
    elif response.status == 0 or (response.status >= 500 and response.status <= 599):
        return RetryDecision(retry=True, wait_seconds=float(backoff_factor ** attempt))
    return RetryDecision(retry=False, wait_seconds=0.0)

def _decode_wire_body(raw: bytes, headers: Any) -> bytes:
    if (headers.get("Content-Encoding") or "").lower() == "gzip":
        return gzip.decompress(raw)
    return raw

def fetch_json(
    url: str,
    timeout_seconds: int,
    headers: dict[str, str] | None = None,
) -> ApiResponse:
    request_header = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip"
    }
    request_header = request_header | (headers or {})

    request = Request(url=url, headers=request_header, method="GET")

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read()
            payload = json.loads(_decode_wire_body(raw, response.headers))
            return ApiResponse(
                status=response.status, 
                payload=payload, 
                size_bytes=len(raw)
            )
    except HTTPError as error:
        raw = error.read()
        payload_str = _decode_wire_body(raw, error.headers)
        try:
            return ApiResponse(
                status=error.code, 
                payload=json.loads(payload_str), 
                error=str(error), 
                size_bytes=len(raw)
            )
        except json.JSONDecodeError:
            return ApiResponse(
                status=error.code, 
                payload={"raw_body": payload_str.decode("utf-8", errors="replace")}, 
                error=str(error), 
                size_bytes=len(raw)
            )
    except URLError as error:
        return ApiResponse(
            status=0, 
            payload={"error": str(error)}, 
            error=str(error)
        )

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

    authed_params = {**params, param_name: api_key}

    safe_params = {**params, param_name: "***"}

    return authed_params, safe_params

def apply_header_auth(
    auth_config: dict[str, Any]
) -> dict[str, str]:

    if (auth_config.get("type") != "header"):
        return {}

    pairs = auth_config.get("headers") or [auth_config]

    headers = {}

    for pair in pairs:
        api_key = os.getenv(pair["env_var"])
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {pair['env_var']}")
        headers[pair["header_name"]] = api_key

    return headers

@dataclass(frozen=True)
class PreparedRequest:
    url: str
    params: dict[str, Any]
    safe_params: dict[str, Any]

def prepare_request(
    source_config: dict[str, Any],
    endpoint_config: dict[str, Any],
    values: dict[str, Any],
) -> PreparedRequest:
    base_url = source_config["base_url"].rstrip("/")
    path = endpoint_config["path"]
    params = render_mapping(endpoint_config.get("params", {}), values)
    authed_params, safe_params = apply_query_param_auth(params=params, auth_config=source_config.get("auth", {}))
    url = base_url + path + "?" + urlencode(authed_params)
    return PreparedRequest(url=url, params=authed_params, safe_params=safe_params)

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
                with open(dest_path, "wb") as out:
                    while chunk := response.read(1 << 20):
                        out.write(chunk)
                        size += len(chunk)
                    content_length = response.headers.get("Content-Length")
                    content_encoding = response.headers.get("Content-Encoding")
                    if not content_encoding and content_length is not None:
                        expected = int(content_length)
                        if size != expected:
                            return DownloadResult(status=0, size_bytes=size, error_body=f"truncated body: got {size} of {expected} bytes")
                return DownloadResult(status=response.status, size_bytes=size)
        except HTTPError as error:
            location = error.headers.get("Location")
            if error.code in _REDIRECT_CODES and location:
                current_url = urljoin(current_url, location)
                current_headers = {}
                continue
            return DownloadResult(status=error.code, size_bytes=0, error_body=error.read(2000).decode("utf-8", errors="replace"))
        except URLError as error:
            return DownloadResult(status=0, size_bytes=0, error_body=str(error))

    return DownloadResult(status=0, size_bytes=0, error_body=f"too many redirects (> {max_redirects})")