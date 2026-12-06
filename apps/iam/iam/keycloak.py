from __future__ import annotations

import secrets
import time
from urllib.parse import quote

import httpx

from iam import store

_PAGE = 1000


class KeycloakRejected(Exception):
    pass
def _seg(value: str) -> str:
    if value in ("", ".", ".."):
        raise store.NotFound(f"id {value!r}")
    return quote(value, safe="")


class KeycloakAdmin:
    def __init__(
        self,
        base_url: str,
        realm: str,
        client_id: str,
        client_secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        root = base_url.rstrip("/")
        self._token_url = f"{root}/realms/{realm}/protocol/openid-connect/token"
        self._admin = f"{root}/admin/realms/{realm}"
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = httpx.AsyncClient(transport=transport, timeout=10.0)
        self._token: tuple[str, float] | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get_token(self) -> str:
        if self._token is not None and time.monotonic() < self._token[1]:
            return self._token[0]
        resp = await self._http.post(
            self._token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = (body["access_token"], time.monotonic() + body["expires_in"] - 10)
        return self._token[0]

    async def _request(self, method: str, path: str, **kw) -> httpx.Response:
        headers = {"Authorization": f"Bearer {await self._get_token()}"}
        resp = await self._http.request(method, f"{self._admin}{path}", headers=headers, **kw)
        if resp.status_code == 404:
            raise store.NotFound(path)
        if resp.status_code == 409:
            raise store.Conflict(path)
        if resp.status_code == 400:
            try:
                body = resp.json()
            except ValueError:
                body = {}
            message = None
            if isinstance(body, dict):
                message = body.get("errorMessage") or body.get("error_description") or body.get("error")
            raise KeycloakRejected(message or resp.text or "Keycloak rejected the data (400)")
        resp.raise_for_status()
        return resp

    async def list_users(self) -> list[dict]:
        resp = await self._request("GET", "/users", params={"max": _PAGE})
        return resp.json()

    async def get_user(self, user_id: str) -> dict:
        return (await self._request("GET", f"/users/{_seg(user_id)}")).json()

    async def create_user(
        self, username: str, email: str, first_name: str, last_name: str
    ) -> tuple[str, str]:
        password = secrets.token_urlsafe(12)
        resp = await self._request(
            "POST",
            "/users",
            json={
                "username": username,
                "email": email,
                "firstName": first_name,
                "lastName": last_name,
                "enabled": True,
                "emailVerified": True,
                "credentials": [{"type": "password", "value": password, "temporary": True}],
            },
        )
        return resp.headers["Location"].rsplit("/", 1)[-1], password

    async def set_enabled(self, user_id: str, enabled: bool) -> None:
        user = await self.get_user(user_id)
        user["enabled"] = enabled
        await self._request("PUT", f"/users/{_seg(user_id)}", json=user)

    async def reset_password(self, user_id: str) -> str:
        password = secrets.token_urlsafe(12)
        await self._request(
            "PUT",
            f"/users/{_seg(user_id)}/reset-password",
            json={"type": "password", "value": password, "temporary": True},
        )
        return password

    async def delete_user(self, user_id: str) -> None:
        await self._request("DELETE", f"/users/{_seg(user_id)}")

    async def list_groups(self) -> list[dict]:
        resp = await self._request("GET", "/groups", params={"max": _PAGE})
        return [{"id": g["id"], "name": g["name"]} for g in resp.json()]

    async def create_group(self, name: str) -> str:
        resp = await self._request("POST", "/groups", json={"name": name})
        return resp.headers["Location"].rsplit("/", 1)[-1]

    async def delete_group(self, group_id: str) -> None:
        await self._request("DELETE", f"/groups/{_seg(group_id)}")

    async def user_groups(self, user_id: str) -> list[str]:
        resp = await self._request("GET", f"/users/{_seg(user_id)}/groups")
        return [g["name"] for g in resp.json()]

    async def group_members(self, group_id: str) -> list[dict]:
        resp = await self._request("GET", f"/groups/{_seg(group_id)}/members", params={"max": _PAGE})
        return resp.json()

    async def add_to_group(self, user_id: str, group_id: str) -> None:
        await self._request("PUT", f"/users/{_seg(user_id)}/groups/{_seg(group_id)}")

    async def remove_from_group(self, user_id: str, group_id: str) -> None:
        await self._request("DELETE", f"/users/{_seg(user_id)}/groups/{_seg(group_id)}")

    async def group_id(self, name: str) -> str:
        for g in await self.list_groups():
            if g["name"] == name:
                return g["id"]
        raise store.NotFound(f"group {name}")
