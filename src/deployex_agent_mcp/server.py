"""MCP server wrapping the DeployEx Agent API.

Exposes the API's read and operate calls as MCP tools, plus a fleet-wide `check_rollout`
tool that mirrors the Agent API guide's own "Check a rollout from a pipeline" recipe
(https://github.com/deployex/deployex/blob/main/guides/docs/agent-api/README.md#check-a-rollout-from-a-pipeline)
across every configured host instead of one.

Configuration is through environment variables, read once at startup:

- DEPLOYEX_AGENT_API_TOKEN (required): the bearer token. Its scopes (`read`, `operate`)
  decide which tools can succeed - the Agent API itself returns 403 for a scope a token
  does not have, so there is nothing else to configure here.
- DEPLOYEX_AGENT_API_URL (default "http://localhost:5002"): the primary host every tool
  but `check_rollout` talks to.
- DEPLOYEX_AGENT_API_HOSTS (optional): a comma-separated list of hosts for `check_rollout`
  to poll, e.g. "http://10.0.1.11:5002,http://10.0.1.12:5002". The first host is also the
  primary host, in place of DEPLOYEX_AGENT_API_URL. Without it, `check_rollout` only
  checks the primary host.
- DEPLOYEX_AGENT_API_TIMEOUT (default "10.0"): per-request timeout, in seconds.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from .client import AgentApiClient, AgentApiError

mcp = FastMCP("deployex-agent-api")

_clients: dict[str, AgentApiClient] | None = None


def _env_hosts() -> list[str]:
    hosts = os.environ.get("DEPLOYEX_AGENT_API_HOSTS")
    if hosts:
        return [host.strip() for host in hosts.split(",") if host.strip()]
    return [os.environ.get("DEPLOYEX_AGENT_API_URL", "http://localhost:5002")]


def _build_clients() -> dict[str, AgentApiClient]:
    token = os.environ.get("DEPLOYEX_AGENT_API_TOKEN")
    if not token:
        raise RuntimeError("DEPLOYEX_AGENT_API_TOKEN is not set")

    timeout = float(os.environ.get("DEPLOYEX_AGENT_API_TIMEOUT", "10.0"))
    return {host: AgentApiClient(host, token, timeout=timeout) for host in _env_hosts()}


def _get_clients() -> dict[str, AgentApiClient]:
    global _clients
    if _clients is None:
        _clients = _build_clients()
    return _clients


def _primary_client() -> AgentApiClient:
    """The first configured host. Every tool but `check_rollout` acts on just this one -
    the Agent API itself only ever answers for the host that received the call."""
    return next(iter(_get_clients().values()))


# ---------------------------------------------------------------------------
# Node - DeployEx itself, distinct from the apps it monitors
# ---------------------------------------------------------------------------


@mcp.tool()
async def get_node() -> dict:
    """DeployEx itself on the primary host: node name, version, start time, OTP/Elixir
    versions, and the host it runs on (OS, uptime, CPU, memory)."""
    return await _primary_client().get_node()


@mcp.tool()
async def get_node_versions() -> dict:
    """The hot upgrades DeployEx applied to itself on the primary host. A full
    installation is not recorded here, only hot upgrades."""
    return await _primary_client().get_node_versions()


@mcp.tool()
async def get_node_relup(from_version: str, to_version: str) -> dict:
    """The relup DeployEx kept for a hot upgrade of itself between two versions, on the
    primary host: the steps it ran, and what each one did."""
    return await _primary_client().get_node_relup(from_version, to_version)


@mcp.tool()
async def get_node_appup(from_version: str, to_version: str) -> dict:
    """The appups DeployEx kept for a hot upgrade of itself between two versions, on the
    primary host: under `apps`, one entry for every OTP application whose code the upgrade
    replaced, with its new `vsn`, the `appup` script it was upgraded with, and in `jellyfish`
    what Jellyfish recorded when it wrote that script (`name`, `type`, `from`, `to` and the
    `raw` file). An application whose appup has no Jellyfish metadata is not listed. Where `get_node_relup` shows the steps the node ran, this shows the
    instructions they were built from. A 404 means none was kept: a DeployEx release without
    this resource, or an upgrade from before it."""
    return await _primary_client().get_node_appup(from_version, to_version)


# ---------------------------------------------------------------------------
# Apps - the apps DeployEx monitors on the primary host
# ---------------------------------------------------------------------------


@mcp.tool()
async def list_apps() -> dict:
    """Every app the primary host monitors: mode, ghosted versions, instances, and readiness.

    `readiness.type` is "timeout", "otp" or "http", and `readiness.checks_application_health`
    is false for "timeout" and for "otp" with no custom function - both only prove the
    release booted, not that it can serve a request. A "running" app with
    checks_application_health false can still be answering every request with an error;
    only a true value ruled that out before DeployEx promoted it."""
    return await _primary_client().list_apps()


@mcp.tool()
async def get_app(name: str) -> dict:
    """One monitored app on the primary host: its mode, ghosted versions, instances (each
    with its sname, version, and status), and readiness - see `list_apps` for what
    `readiness.checks_application_health` means."""
    return await _primary_client().get_app(name)


@mcp.tool()
async def get_app_versions(name: str) -> dict:
    """The version history of one app on the primary host, including which versions were
    hot-upgraded versus fully deployed, and which version each one started from."""
    return await _primary_client().get_app_versions(name)


@mcp.tool()
async def get_app_relup(name: str, from_version: str, to_version: str) -> dict:
    """The relup DeployEx kept for a hot upgrade of one app between two versions, on the
    primary host: the steps it ran, and what each one did."""
    return await _primary_client().get_app_relup(name, from_version, to_version)


@mcp.tool()
async def get_app_appup(name: str, from_version: str, to_version: str) -> dict:
    """The appups DeployEx kept for a hot upgrade of one app between two versions, on the
    primary host: under `apps`, one entry for every OTP application whose code the upgrade
    replaced - the app itself and the dependencies that changed - with its new `vsn`, the
    `appup` script it was upgraded with, and in `jellyfish` what Jellyfish recorded when it
    wrote that script (`name`, `type`, `from`, `to` and the `raw` file). An application whose
    appup has no Jellyfish metadata is not listed. Use it with
    `get_app_relup` to see why an upgrade did what it did: the appup says how each module
    was meant to be replaced, the relup what the node ran. A 404 means none was kept."""
    return await _primary_client().get_app_appup(name, from_version, to_version)


@mcp.tool()
async def get_app_ghosted(name: str) -> dict:
    """The ghosted versions of one app on the primary host - versions that failed their
    readiness check and were never put in front of traffic there."""
    return await _primary_client().get_app_ghosted(name)


@mcp.tool()
async def get_app_logs(
    name: str,
    sname: str,
    log_type: str,
    since: str | None = None,
    limit: int | None = None,
) -> dict:
    """Stdout or stderr lines of one instance of an app, on the primary host.

    `sname` is an instance's short name, from get_app or get_app_versions. `log_type` is
    "stdout" or "stderr". `since` is an ISO 8601 timestamp with an offset - pass the last
    timestamp seen to poll forward from there. `limit` caps the number of lines returned
    (1-10000, default 1000); DeployEx keeps lines for logs_retention_time_ms (one hour by
    default) and clears them on its own restart.
    """
    return await _primary_client().get_app_logs(name, sname, log_type, since=since, limit=limit)


# ---------------------------------------------------------------------------
# Operate - needs a token with the "operate" scope, or the Agent API answers 403
# ---------------------------------------------------------------------------


@mcp.tool()
async def restart_app(name: str) -> dict:
    """Full Restart of an app on the primary host: stops every instance and deploys each
    again. The app is down until its first instance is back. Requires a token with the
    "operate" scope."""
    return await _primary_client().restart_app(name)


@mcp.tool()
async def remove_ghosted_version(name: str, version: str) -> dict:
    """Removes one ghosted version of an app on the primary host, so DeployEx deploys it
    again if current.json still names it. Requires a token with the "operate" scope."""
    return await _primary_client().remove_ghosted_version(name, version)


@mcp.tool()
async def clear_ghosted_versions(name: str) -> dict:
    """Clears every ghosted version of an app on the primary host. Requires a token with
    the "operate" scope."""
    return await _primary_client().clear_ghosted_versions(name)


@mcp.tool()
async def set_app_mode(name: str, mode: str, version: str | None = None) -> dict:
    """Sets an app's deployment mode on the primary host: "automatic", or "manual" pinned
    to `version` (required when mode is "manual", and must be a version already in the
    app's history). Requires a token with the "operate" scope."""
    return await _primary_client().set_app_mode(name, mode, version)


# ---------------------------------------------------------------------------
# Fleet - every host in DEPLOYEX_AGENT_API_HOSTS, not just the primary one
# ---------------------------------------------------------------------------


@mcp.tool()
async def check_rollout(name: str, version: str) -> dict:
    """Checks whether a rollout of `version` for app `name` reached every configured host,
    the way a deploy pipeline would (see the Agent API guide's "Check a rollout from a
    pipeline": https://github.com/deployex/deployex/blob/main/guides/docs/agent-api/README.md#check-a-rollout-from-a-pipeline).

    Each host answers for itself only: with several DeployEx hosts connected, one host can
    ghost a bad version on its own, so checking a single host says nothing about the rest.
    This queries every host in DEPLOYEX_AGENT_API_HOSTS (or the single primary host, if
    that is not set) and reports each one as:

    - "running": every instance on that host is on `version` and running
    - "ghosted": that host ghosted `version`
    - "not_yet_running": still catching up - an older version, or not every instance is up
    - "unreachable": the host did not answer

    A ghosted result is not urgent for the running application: DeployEx never stops the
    previous version until the new one passes its readiness check, so a ghosted version was
    never serving anything. It does mean current.json should point back at a known-good
    version, so a new or restarted host does not spend its own deploy_rollback_timeout_ms
    rediscovering the same bad release.

    "running" means the release passed whatever readiness check that app is configured with -
    see `list_apps`'s note on `readiness.checks_application_health`. With that false, "running"
    only proves the release booted, not that it can serve a request; call `get_app` on a host
    that matters and check its readiness before trusting "running" alone.
    """
    results: dict[str, dict[str, Any]] = {}

    async def check_one(host: str, client: AgentApiClient) -> None:
        try:
            app = await client.get_app(name)
        except AgentApiError as exc:
            results[host] = {"status": "unreachable", "detail": str(exc)}
            return

        if version in app.get("ghosted_versions", []):
            results[host] = {"status": "ghosted"}
            return

        instances = app.get("instances", [])
        on_version = all(
            instance.get("version") == version and instance.get("status") == "running"
            for instance in instances
        )

        if on_version and instances and len(instances) == app.get("replicas"):
            results[host] = {"status": "running"}
        else:
            results[host] = {
                "status": "not_yet_running",
                "instances": [
                    {
                        "sname": instance.get("sname"),
                        "version": instance.get("version"),
                        "status": instance.get("status"),
                    }
                    for instance in instances
                ],
            }

    await asyncio.gather(*(check_one(host, client) for host, client in _get_clients().items()))

    if any(result["status"] == "ghosted" for result in results.values()):
        overall = "ghosted"
    elif any(result["status"] != "running" for result in results.values()):
        overall = "not_yet_running"
    else:
        overall = "running"

    return {"overall": overall, "hosts": results}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
