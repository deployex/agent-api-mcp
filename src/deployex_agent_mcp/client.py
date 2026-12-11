"""Thin async client for one DeployEx host's Agent API.

Wraps the HTTP resources documented at
https://github.com/deployex/deployex/blob/main/guides/docs/agent-api/README.md and
specified in https://github.com/deployex/deployex/blob/main/guides/docs/agent-api/openapi.yaml.
"""

from __future__ import annotations

from typing import Any

import httpx


class AgentApiError(Exception):
    """A non-2xx response from the Agent API, or a transport failure reaching it."""

    def __init__(self, message: str, *, status_code: int | None = None, host: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.host = host


class AgentApiClient:
    """The Agent API of one DeployEx host, at `base_url` (e.g. "http://10.0.1.11:5002")."""

    def __init__(self, base_url: str, token: str, *, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            raise AgentApiError(
                f"{self.base_url} is unreachable: {exc}", host=self.base_url
            ) from exc

        if response.status_code >= 400:
            raise AgentApiError(
                _error_detail(response), status_code=response.status_code, host=self.base_url
            )

        if not response.content:
            return {}

        return response.json()

    # -- Node ---------------------------------------------------------------

    async def get_node(self) -> dict:
        return await self._request("GET", "/v1/node")

    async def get_node_versions(self) -> dict:
        return await self._request("GET", "/v1/node/versions")

    async def get_node_relup(self, from_version: str, to_version: str) -> dict:
        return await self._request("GET", f"/v1/node/relups/{from_version}/{to_version}")

    async def get_node_appup(self, from_version: str, to_version: str) -> dict:
        return await self._request("GET", f"/v1/node/appups/{from_version}/{to_version}")

    # -- Apps -----------------------------------------------------------------

    async def list_apps(self) -> dict:
        return await self._request("GET", "/v1/apps")

    async def get_app(self, name: str) -> dict:
        return await self._request("GET", f"/v1/apps/{name}")

    async def get_app_versions(self, name: str) -> dict:
        return await self._request("GET", f"/v1/apps/{name}/versions")

    async def get_app_relup(self, name: str, from_version: str, to_version: str) -> dict:
        return await self._request("GET", f"/v1/apps/{name}/relups/{from_version}/{to_version}")

    async def get_app_appup(self, name: str, from_version: str, to_version: str) -> dict:
        return await self._request("GET", f"/v1/apps/{name}/appups/{from_version}/{to_version}")

    async def get_app_ghosted(self, name: str) -> dict:
        return await self._request("GET", f"/v1/apps/{name}/ghosted")

    async def get_app_logs(
        self,
        name: str,
        sname: str,
        log_type: str,
        *,
        since: str | None = None,
        limit: int | None = None,
    ) -> dict:
        params: dict[str, Any] = {"sname": sname, "type": log_type}
        if since is not None:
            params["since"] = since
        if limit is not None:
            params["limit"] = limit
        return await self._request("GET", f"/v1/apps/{name}/logs", params=params)

    # -- Operate - needs a token with the "operate" scope -----------------

    async def restart_app(self, name: str) -> dict:
        return await self._request("POST", f"/v1/apps/{name}/restart")

    async def remove_ghosted_version(self, name: str, version: str) -> dict:
        return await self._request("DELETE", f"/v1/apps/{name}/ghosted/{version}")

    async def clear_ghosted_versions(self, name: str) -> dict:
        return await self._request("POST", f"/v1/apps/{name}/ghosted/clear")

    async def set_app_mode(self, name: str, mode: str, version: str | None = None) -> dict:
        body: dict[str, Any] = {"mode": mode}
        if version is not None:
            body["version"] = version
        return await self._request("PUT", f"/v1/apps/{name}/mode", json=body)


def _error_detail(response: httpx.Response) -> str:
    try:
        detail = response.json()["errors"]["detail"]
    except (ValueError, KeyError, TypeError):
        detail = response.text or response.reason_phrase
    return f"{response.status_code}: {detail}"
