"""Tests for opt-in remote control tools, safety confirmation, and cache invalidation."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_leapy.client import LeapmotorService
from mcp_leapy.config import Settings
from mcp_leapy.server import create_server

from .conftest import CountingMockBackend


def _parse_tool_result(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None) is not None:
        return dict(result.structured_content)
    return dict(json.loads(result.content[0].text))


async def test_control_tools_not_registered_without_pin(
    counting_backend: CountingMockBackend,
) -> None:
    settings = Settings(
        leapmotor_mock_mode=True,
        leapmotor_enable_control=True,
        leapmotor_operation_password=None,
    )
    server = create_server(settings, service=LeapmotorService(settings, backend=counting_backend))
    tool_names = {tool.name for tool in await server.list_tools()}
    assert "control_locks" not in tool_names
    assert "control_climate" not in tool_names
    assert "control_charging" not in tool_names
    assert "find_vehicle" not in tool_names


async def test_control_tools_enabled_guardrails_and_cache_invalidation(
    control_settings: Settings,
    counting_backend: CountingMockBackend,
) -> None:
    service = LeapmotorService(control_settings, backend=counting_backend)
    server = create_server(control_settings, service=service)

    tool_names = {tool.name for tool in await server.list_tools()}
    assert {"control_climate", "control_charging", "control_locks", "find_vehicle"} <= tool_names

    # Populate status cache
    _, _, cached_before = await service.get_vehicle_status()
    assert cached_before is False
    assert counting_backend.status_calls == 1

    # Unlock without confirm=True must fail
    with pytest.raises(ToolError, match="confirm=True"):
        await server.call_tool("control_locks", {"action": "unlock"})

    # Unlock with confirm=True succeeds and invalidates cache
    res = _parse_tool_result(
        await server.call_tool("control_locks", {"action": "unlock", "confirm": True})
    )
    assert res["action"] == "unlock"
    assert counting_backend.control_calls[-1][0] == "unlock_vehicle"

    # Next status read must bypass stale cache and see updated unlocked state
    _, status_after, cached_after = await service.get_vehicle_status()
    assert cached_after is False
    assert status_after.is_locked is False
    assert counting_backend.status_calls == 2

    # Climate validation & call
    with pytest.raises(ToolError, match="16 and 32"):
        await server.call_tool("control_climate", {"action": "ac_on", "target_temp_c": 40})

    climate_res = _parse_tool_result(
        await server.call_tool("control_climate", {"action": "ac_on", "target_temp_c": 22})
    )
    assert climate_res["target_temp_c"] == 22

    # Charging limit validation & call
    with pytest.raises(ToolError, match="charge_limit_percent"):
        await server.call_tool("control_charging", {"action": "set_limit"})

    limit_res = _parse_tool_result(
        await server.call_tool(
            "control_charging", {"action": "set_limit", "charge_limit_percent": 90}
        )
    )
    assert limit_res["charge_limit_percent"] == 90

    find_res = _parse_tool_result(await server.call_tool("find_vehicle", {}))
    assert find_res["action"] == "find_vehicle"
