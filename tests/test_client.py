import httpx
import pytest

from deployex_agent_mcp.client import AgentApiClient, AgentApiError


def make_client(handler) -> AgentApiClient:
    client = AgentApiClient("http://10.0.1.11:5002", "ci-token")
    client._client = httpx.AsyncClient(
        base_url=client.base_url,
        headers={"Authorization": "Bearer ci-token"},
        transport=httpx.MockTransport(handler),
    )
    return client


async def test_get_app_sends_the_bearer_token_and_parses_json():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers["authorization"]
        seen["path"] = request.url.path
        return httpx.Response(200, json={"name": "myphoenixapp", "ghosted_versions": []})

    client = make_client(handler)

    app = await client.get_app("myphoenixapp")

    assert app == {"name": "myphoenixapp", "ghosted_versions": []}
    assert seen["authorization"] == "Bearer ci-token"
    assert seen["path"] == "/v1/apps/myphoenixapp"


async def test_the_appup_tools_request_the_paths_of_the_two_versions():
    seen = []
    appup = {"from_version": "1.4.1", "to_version": "1.4.2", "apps": []}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json=appup)

    client = make_client(handler)

    assert await client.get_app_appup("myphoenixapp", "1.4.1", "1.4.2") == appup
    assert await client.get_node_appup("0.9.4", "0.9.5") == appup

    assert seen == [
        ("GET", "/v1/apps/myphoenixapp/appups/1.4.1/1.4.2"),
        ("GET", "/v1/node/appups/0.9.4/0.9.5"),
    ]


async def test_get_app_logs_sends_query_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"logs": [], "truncated": False})

    client = make_client(handler)

    await client.get_app_logs(
        "myphoenixapp", "myphoenixapp-kxp3wq", "stdout", since="2026-10-23T09:12:00Z", limit=50
    )

    assert seen["params"] == {
        "sname": "myphoenixapp-kxp3wq",
        "type": "stdout",
        "since": "2026-10-23T09:12:00Z",
        "limit": "50",
    }


async def test_set_app_mode_sends_a_json_body():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["body"] = request.read()
        return httpx.Response(
            200, json={"name": "myphoenixapp", "mode": "manual", "manual_version": "1.4.1"}
        )

    client = make_client(handler)

    result = await client.set_app_mode("myphoenixapp", "manual", "1.4.1")

    assert seen["method"] == "PUT"
    assert b'"mode":"manual"' in seen["body"] or b'"mode": "manual"' in seen["body"]
    assert result["mode"] == "manual"


async def test_a_404_raises_agent_api_error_with_the_documented_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"errors": {"detail": "app not found"}})

    client = make_client(handler)

    with pytest.raises(AgentApiError) as excinfo:
        await client.get_app("not-a-real-app")

    assert excinfo.value.status_code == 404
    assert "app not found" in str(excinfo.value)


async def test_a_non_json_error_body_falls_back_to_the_response_text():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    client = make_client(handler)

    with pytest.raises(AgentApiError) as excinfo:
        await client.get_node()

    assert excinfo.value.status_code == 503
    assert "service unavailable" in str(excinfo.value)


async def test_a_transport_failure_raises_agent_api_error_naming_the_host():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = make_client(handler)

    with pytest.raises(AgentApiError) as excinfo:
        await client.get_node()

    assert "10.0.1.11:5002" in str(excinfo.value)
    assert excinfo.value.host == "http://10.0.1.11:5002"


async def test_restart_app_returns_the_202_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"name": "myphoenixapp", "restart": "accepted"})

    client = make_client(handler)

    result = await client.restart_app("myphoenixapp")

    assert result == {"name": "myphoenixapp", "restart": "accepted"}


async def test_a_response_with_no_body_returns_an_empty_dict():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"")

    client = make_client(handler)

    result = await client.get_app_ghosted("myphoenixapp")

    assert result == {}
