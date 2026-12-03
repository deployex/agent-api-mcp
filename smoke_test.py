"""Manual end-to-end smoke test: a fake Agent API + a real MCP client over stdio.

Not part of the pytest suite - this exercises the actual stdio transport and tool
dispatch, which the mocked unit tests never touch. Run with:

    uv run python smoke_test.py
"""

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

APP_SNAPSHOT = {
    "name": "myphoenixapp",
    "language": "elixir",
    "replicas": 1,
    "mode": "automatic",
    "manual_version": None,
    "ghosted_versions": [],
    "instances": [
        {
            "sname": "myphoenixapp-kxp3wq",
            "node": "myphoenixapp-kxp3wq@localhost",
            "version": "1.4.2",
            "status": "running",
            "otp": "connected",
            "last_deployment": "hot_upgrade",
            "crash_restart_count": 0,
            "force_restart_count": 0,
            "started_at": "2026-10-23T09:12:45Z",
            "ports": [{"key": "PORT", "port": 4000}],
        }
    ],
}


class FakeAgentApi(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer smoke-token":
            self._json(401, {"errors": {"detail": "unauthorized"}})
        elif self.path == "/v1/apps/myphoenixapp":
            self._json(200, APP_SNAPSHOT)
        else:
            self._json(404, {"errors": {"detail": "not found"}})

    def _json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


async def main() -> None:
    http_server = HTTPServer(("127.0.0.1", 0), FakeAgentApi)
    port = http_server.server_address[1]
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()

    env = {
        **os.environ,
        "DEPLOYEX_AGENT_API_URL": f"http://127.0.0.1:{port}",
        "DEPLOYEX_AGENT_API_TOKEN": "smoke-token",
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "deployex_agent_mcp.server"],
        env=env,
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            tool_names = sorted(tool.name for tool in tools.tools)
            print(f"tools ({len(tool_names)}): {tool_names}")
            assert "check_rollout" in tool_names
            assert "get_app" in tool_names
            assert len(tool_names) == 14, f"expected 14 tools, got {len(tool_names)}"

            result = await session.call_tool("get_app", {"name": "myphoenixapp"})
            assert not result.isError, result.content
            payload = json.loads(result.content[0].text)
            assert payload["name"] == "myphoenixapp"
            print("get_app ->", payload["instances"][0]["version"])

            result = await session.call_tool(
                "check_rollout", {"name": "myphoenixapp", "version": "1.4.2"}
            )
            assert not result.isError, result.content
            payload = json.loads(result.content[0].text)
            print("check_rollout ->", payload)
            assert payload["overall"] == "running"

            result = await session.call_tool("get_app", {"name": "not-a-real-app"})
            assert result.isError
            print("get_app(not-a-real-app) error ->", result.content[0].text)

    http_server.shutdown()
    print("OK")


if __name__ == "__main__":
    asyncio.run(main())
