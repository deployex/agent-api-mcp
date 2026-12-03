import httpx
import pytest

from deployex_agent_mcp import server
from deployex_agent_mcp.client import AgentApiClient


def app_snapshot(*, version: str, status: str = "running", replicas: int = 1, ghosted=None):
    return {
        "name": "myphoenixapp",
        "replicas": replicas,
        "ghosted_versions": ghosted or [],
        "instances": [
            {"sname": f"myphoenixapp-{i}", "version": version, "status": status}
            for i in range(replicas)
        ],
    }


def client_returning(payload=None, *, status_code: int = 200, raise_connect_error=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if raise_connect_error:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(status_code, json=payload)

    client = AgentApiClient("http://placeholder", "token")
    client._client = httpx.AsyncClient(
        base_url=client.base_url,
        headers={"Authorization": "Bearer token"},
        transport=httpx.MockTransport(handler),
    )
    return client


@pytest.fixture(autouse=True)
def reset_clients():
    server._clients = None
    yield
    server._clients = None


async def test_check_rollout_is_running_when_every_host_is_on_the_version():
    server._clients = {
        "http://host-a": client_returning(app_snapshot(version="1.4.2")),
        "http://host-b": client_returning(app_snapshot(version="1.4.2")),
    }

    result = await server.check_rollout("myphoenixapp", "1.4.2")

    assert result["overall"] == "running"
    assert result["hosts"]["http://host-a"]["status"] == "running"
    assert result["hosts"]["http://host-b"]["status"] == "running"


async def test_check_rollout_is_ghosted_when_any_host_ghosted_it():
    server._clients = {
        "http://host-a": client_returning(app_snapshot(version="1.4.2")),
        "http://host-b": client_returning(
            app_snapshot(version="1.4.1", ghosted=["1.4.2"])
        ),
    }

    result = await server.check_rollout("myphoenixapp", "1.4.2")

    assert result["overall"] == "ghosted"
    assert result["hosts"]["http://host-b"]["status"] == "ghosted"


async def test_check_rollout_is_not_yet_running_when_a_host_still_catching_up():
    server._clients = {
        "http://host-a": client_returning(app_snapshot(version="1.4.2")),
        "http://host-b": client_returning(app_snapshot(version="1.4.1")),
    }

    result = await server.check_rollout("myphoenixapp", "1.4.2")

    assert result["overall"] == "not_yet_running"
    assert result["hosts"]["http://host-b"]["status"] == "not_yet_running"
    assert result["hosts"]["http://host-b"]["instances"][0]["version"] == "1.4.1"


async def test_check_rollout_is_not_yet_running_when_fewer_instances_than_replicas():
    server._clients = {
        "http://host-a": client_returning(
            {
                "name": "myphoenixapp",
                "replicas": 2,
                "ghosted_versions": [],
                "instances": [
                    {"sname": "myphoenixapp-0", "version": "1.4.2", "status": "running"}
                ],
            }
        ),
    }

    result = await server.check_rollout("myphoenixapp", "1.4.2")

    assert result["overall"] == "not_yet_running"


async def test_check_rollout_reports_unreachable_hosts_without_failing_the_others():
    server._clients = {
        "http://host-a": client_returning(app_snapshot(version="1.4.2")),
        "http://host-b": client_returning(raise_connect_error=True),
    }

    result = await server.check_rollout("myphoenixapp", "1.4.2")

    assert result["overall"] == "not_yet_running"
    assert result["hosts"]["http://host-b"]["status"] == "unreachable"
    assert result["hosts"]["http://host-a"]["status"] == "running"
