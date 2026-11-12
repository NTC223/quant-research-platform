from dataclasses import dataclass
from typing import Any
import gzip
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import os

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