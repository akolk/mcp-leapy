"""Tests for all read-only telemetry & analytics MCP tools and reverse geocoding."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_leapy.client import LeapmotorService
from mcp_leapy.config import Settings
from mcp_leapy.geocoding import ReverseGeocoder
from mcp_leapy.server import create_server

from .conftest import CountingMockBackend


def _parse_tool_result(result: Any) -> dict[str, Any]:
    """Extract JSON dict from a CallToolResult (structured or text content)."""
    if getattr(result, "structured_content", None) is not None:
        return dict(result.structured_content)
    text = result.content[0].text
    return dict(json.loads(text))


async def test_all_nine_readonly_tools_registered_and_control_absent(
    mock_settings: Settings,
    mock_service: LeapmotorService,
) -> None:
    server = create_server(mock_settings, service=mock_service)
    tool_names = {tool.name for tool in await server.list_tools()}

    expected_readonly = {
        "list_vehicles",
        "get_vehicle_overview",
        "get_location",
        "get_charge_status",
        "get_climate_and_cabin",
        "get_doors_windows_and_tires",
        "get_software_info",
        "get_efficiency_and_consumption",
        "get_charging_history",
    }
    assert tool_names == expected_readonly


async def test_readonly_tools_return_structured_telemetry(
    mock_settings: Settings,
    mock_service: LeapmotorService,
) -> None:
    server = create_server(mock_settings, service=mock_service)

    vehicles = _parse_tool_result(await server.call_tool("list_vehicles", {}))
    assert vehicles["count"] == 1
    assert vehicles["vehicles"][0]["model"] == "B10"

    overview = _parse_tool_result(await server.call_tool("get_vehicle_overview", {}))
    assert overview["battery_and_charging"]["soc_percent"] == 78
    assert overview["driving_and_location"]["odometer_km"] == 4825

    location = _parse_tool_result(await server.call_tool("get_location", {}))
    assert location["coordinates"]["latitude"] == pytest.approx(52.3676)
    assert "google.com/maps" in location["maps_urls"]["google_maps"]

    charge = _parse_tool_result(
        await server.call_tool("get_charge_status", {"include_schedule": True})
    )
    assert charge["battery"]["soc_percent"] == 78
    assert charge["charging"]["plug_type"] == "ac_slow"
    assert charge["charging"]["schedule_details"]["chargesoc"] == 80

    climate = _parse_tool_result(await server.call_tool("get_climate_and_cabin", {}))
    assert climate["climate"]["interior_temp_c"] == 19.5

    doors = _parse_tool_result(await server.call_tool("get_doors_windows_and_tires", {}))
    assert doors["doors"]["is_locked"] is True
    assert doors["tires"]["all_ok"] is True
    assert doors["tires"]["pressure_bar"]["front_left"] == 2.5

    software = _parse_tool_result(await server.call_tool("get_software_info", {}))
    assert software["current_version"]["version"] == "1.05.18"
    assert software["update_available"] is False

    efficiency = _parse_tool_result(
        await server.call_tool("get_efficiency_and_consumption", {"days": 7})
    )
    assert efficiency["window_summary"]["efficiency"]["kwh_per_100km"] is not None
    assert efficiency["consumption_breakdown"]["total_kwh"] > 0

    charging_hist = _parse_tool_result(
        await server.call_tool("get_charging_history", {"days": 30})
    )
    assert charging_hist["summary"]["session_count"] >= 2
    assert charging_hist["summary"]["ac_sessions"] >= 1
    assert charging_hist["summary"]["dc_fast_sessions"] >= 1


async def test_analytics_date_validation(
    mock_settings: Settings,
    mock_service: LeapmotorService,
) -> None:
    server = create_server(mock_settings, service=mock_service)

    with pytest.raises(ToolError, match="YYYY-MM-DD"):
        await server.call_tool("get_charging_history", {"start_date": "not-a-date"})

    with pytest.raises(ToolError, match="cannot be after"):
        await server.call_tool(
            "get_efficiency_and_consumption",
            {"start_date": "2026-11-20", "end_date": "2026-11-10"},
        )


async def test_reverse_geocoder_success_cache_and_fallback(
    counting_backend: CountingMockBackend,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "display_name": "Dam Square, Amsterdam, Netherlands",
                "address": {"road": "Dam", "city": "Amsterdam", "country": "Netherlands"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        geocoder = ReverseGeocoder(enabled=True, http_client=http_client)
        settings = Settings(leapmotor_mock_mode=True, leapmotor_reverse_geocode=True)
        service = LeapmotorService(settings, backend=counting_backend)
        server = create_server(settings, service=service, geocoder=geocoder)

        loc1 = _parse_tool_result(await server.call_tool("get_location", {}))
        loc2 = _parse_tool_result(await server.call_tool("get_location", {}))
        assert loc1["address"]["city"] == "Amsterdam"
        assert loc2["address"]["city"] == "Amsterdam"
        # Coordinate cache prevents duplicate Nominatim calls
        assert calls == 1

    # Timeout/error gracefully falls back to None without failing get_location
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(failing_handler)) as http_client:
        geocoder = ReverseGeocoder(enabled=True, http_client=http_client)
        assert await geocoder.reverse(52.3676, 4.9041) is None
