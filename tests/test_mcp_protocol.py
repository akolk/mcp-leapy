"""End-to-end MCP protocol tests (resources, prompts, tools, and HTTP Bearer auth)."""

from __future__ import annotations

import json

import httpx
from pydantic import SecretStr

from mcp_leapy.client import LeapmotorService
from mcp_leapy.config import Settings
from mcp_leapy.server import build_http_app, create_server

from .conftest import CountingMockBackend


async def test_resources_and_prompts(
    mock_settings: Settings,
    mock_service: LeapmotorService,
) -> None:
    server = create_server(mock_settings, service=mock_service)

    resources = await server.list_resources()
    assert any(str(r.uri) == "leapmotor://vehicles" for r in resources)

    templates = await server.list_resource_templates()
    assert any(t.uri_template == "leapmotor://vehicles/{vin}/status" for t in templates)

    # Read static resource
    vehicles_contents = list(await server.read_resource("leapmotor://vehicles"))
    vehicles_data = json.loads(vehicles_contents[0].content)
    assert len(vehicles_data) == 1
    vin = vehicles_data[0]["vin"]

    # Read templated status resource
    status_contents = list(await server.read_resource(f"leapmotor://vehicles/{vin}/status"))
    status_data = json.loads(status_contents[0].content)
    assert status_data["vehicle"]["vin"] == vin
    assert status_data["battery_and_charging"]["soc_percent"] == 78

    # Prompts
    prompts = await server.list_prompts()
    prompt_names = {p.name for p in prompts}
    assert {"trip_readiness_check", "weekly_efficiency_report"} <= prompt_names

    rendered = await server.get_prompt("trip_readiness_check", {"trip_distance_km": "220"})
    assert "220 km" in rendered.messages[0].content.text


async def test_streamable_http_health_and_bearer_auth(
    counting_backend: CountingMockBackend,
) -> None:
    settings = Settings(
        leapmotor_mock_mode=True,
        mcp_transport="streamable-http",
        mcp_host="127.0.0.1",
        mcp_http_auth_token=SecretStr("super-secret-token"),
    )
    service = LeapmotorService(settings, backend=counting_backend)
    server = create_server(settings, service=service)
    app = build_http_app(server, settings)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        # /health is exempt from Bearer auth for Docker healthchecks
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["mock_mode"] is True

        # /mcp rejects missing or wrong Bearer token
        unauth = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401

        wrong = await client.post(
            "/mcp",
            headers={"Authorization": "Bearer wrong-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert wrong.status_code == 401
