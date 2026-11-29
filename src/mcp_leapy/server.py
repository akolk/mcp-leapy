"""MCPServer construction, resources, prompts, and Streamable HTTP auth wrapper."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .client import LeapmotorService, LeapmotorServiceError
from .config import Settings
from .formatting import format_vehicle_overview, format_vehicle_summary
from .geocoding import ReverseGeocoder
from .tools import (
    register_analytics_tools,
    register_control_tools,
    register_telemetry_tools,
)

logger = logging.getLogger(__name__)

_SERVER_INSTRUCTIONS = (
    "Use these tools to inspect Leapmotor electric vehicles (B03X, B05, B10, C10, T03). "
    "Start with `get_vehicle_overview` for general status questions, `get_location` for GPS, "
    "`get_charge_status` for battery & charging details, `get_efficiency_and_consumption` for "
    "kWh/100km efficiency and energy breakdown, and `get_charging_history` for past sessions. "
    "If only one car is linked to the account, you can omit the `vin` parameter."
)


@dataclass(slots=True)
class AppContext:
    """Lifespan context shared across the MCP server."""

    settings: Settings
    service: LeapmotorService
    geocoder: ReverseGeocoder


class BearerTokenAuthMiddleware:
    """Lightweight ASGI Bearer-token guard for Streamable HTTP deployments."""

    def __init__(
        self,
        app: ASGIApp,
        token: str,
        *,
        exempt_paths: frozenset[str] = frozenset({"/health"}),
    ) -> None:
        self.app = app
        self._token = token
        self._exempt_paths = exempt_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path in self._exempt_paths:
            await self.app(scope, receive, send)
            return

        auth_header: str | None = None
        for raw_name, raw_value in scope.get("headers", []):
            if raw_name.lower() == b"authorization":
                auth_header = raw_value.decode("latin-1")
                break

        expected = f"Bearer {self._token}"
        if auth_header is None or not hmac.compare_digest(auth_header, expected):
            response = JSONResponse(
                {"error": "unauthorized", "detail": "Missing or invalid Bearer token."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


def create_server(
    settings: Settings | None = None,
    *,
    service: LeapmotorService | None = None,
    geocoder: ReverseGeocoder | None = None,
) -> MCPServer[AppContext]:
    """Build and configure the `mcp-leapy` MCPServer instance."""
    resolved_settings = settings or Settings()
    resolved_service = service or LeapmotorService(resolved_settings)
    resolved_geocoder = geocoder or ReverseGeocoder(
        enabled=resolved_settings.leapmotor_reverse_geocode
    )

    @asynccontextmanager
    async def lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        try:
            yield AppContext(
                settings=resolved_settings,
                service=resolved_service,
                geocoder=resolved_geocoder,
            )
        finally:
            await resolved_geocoder.close()
            await resolved_service.close()

    server: MCPServer[AppContext] = MCPServer(
        name="mcp-leapy",
        title="Leapmotor Vehicle MCP Server",
        description=(
            "Query live telemetry, location, battery/charging status, efficiency, and "
            "charging history for Leapmotor vehicles (B03X, B05, B10, C10, T03)."
        ),
        instructions=_SERVER_INSTRUCTIONS,
        version=__version__,
        lifespan=lifespan,
    )

    # Always register read-only telemetry & analytics tools
    register_telemetry_tools(server, resolved_service, resolved_geocoder)
    register_analytics_tools(server, resolved_service)

    # Conditionally register remote control tools ONLY when explicitly opted in + PIN set
    if resolved_settings.control_enabled:
        logger.info("Remote vehicle control tools ENABLED (LEAPMOTOR_ENABLE_CONTROL=true)")
        register_control_tools(server, resolved_service)
    elif resolved_settings.leapmotor_enable_control:
        logger.warning(
            "LEAPMOTOR_ENABLE_CONTROL=true was set, but LEAPMOTOR_OPERATION_PASSWORD is empty; "
            "remote control tools remain DISABLED."
        )

    # ---- Resources ----

    @server.resource(
        "leapmotor://vehicles",
        name="vehicles",
        title="Leapmotor Vehicles",
        description="JSON list of Leapmotor vehicles linked to this account.",
        mime_type="application/json",
    )
    async def vehicles_resource() -> str:
        try:
            vehicles = await resolved_service.list_vehicles()
        except LeapmotorServiceError as exc:
            raise ResourceError(str(exc)) from exc
        default_vin = resolved_settings.leapmotor_default_vin
        if not default_vin and len(vehicles) == 1:
            default_vin = vehicles[0].vin
        payload = [
            format_vehicle_summary(vehicle, default_vin=default_vin) for vehicle in vehicles
        ]
        return json.dumps(payload, indent=2)

    @server.resource(
        "leapmotor://vehicles/{vin}/status",
        name="vehicle_status",
        title="Vehicle Live Status",
        description="Live or recently cached overview snapshot for a specific Leapmotor VIN.",
        mime_type="application/json",
    )
    async def vehicle_status_resource(vin: str) -> str:
        try:
            vehicle, status, from_cache = await resolved_service.get_vehicle_status(vin)
        except LeapmotorServiceError as exc:
            raise ResourceError(str(exc)) from exc
        overview = format_vehicle_overview(vehicle, status, from_cache=from_cache)
        return json.dumps(overview, indent=2)

    # ---- Prompts ----

    @server.prompt(
        title="Trip Readiness Check",
        description=(
            "Inspect battery SoC, range, tire pressures, climate, and location before a trip."
        ),
    )
    def trip_readiness_check(vin: str | None = None, trip_distance_km: int | None = None) -> str:
        vin_clause = f" for vehicle VIN `{vin}`" if vin else ""
        distance_clause = (
            f" I am planning a trip of about {trip_distance_km} km."
            if trip_distance_km is not None
            else ""
        )
        return (
            f"Perform a pre-trip readiness check{vin_clause}.{distance_clause} "
            "Call `get_vehicle_overview`, `get_charge_status`, and `get_doors_windows_and_tires`. "
            "Summarize: (1) current battery SoC and realistic range vs. the trip distance, "
            "(2) whether the car is still plugged in or charging, (3) tire pressures and alerts, "
            "(4) lock/door/window status, and (5) cabin vs. outdoor temperature."
        )

    @server.prompt(
        title="Weekly Efficiency Report",
        description=(
            "Summarize recent driving efficiency, energy split, and charging sessions."
        ),
    )
    def weekly_efficiency_report(vin: str | None = None, days: int = 7) -> str:
        vin_clause = f" for vehicle VIN `{vin}`" if vin else ""
        return (
            f"Create an EV efficiency and charging report over the last {days} days{vin_clause}. "
            f"Call `get_efficiency_and_consumption(days={days})` and "
            f"`get_charging_history(days={days})`. "
            "Report average efficiency in kWh/100km and km/kWh, total distance driven, "
            "energy split between driving vs. climate/A/C vs. other, weekly trend if available, "
            "and total AC vs. DC energy charged."
        )

    # ---- Health check endpoint for Streamable HTTP / Docker ----

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health_check(_request: Request) -> Response:
        return JSONResponse(
            {
                "status": "ok",
                "server": "mcp-leapy",
                "version": __version__,
                "mock_mode": resolved_settings.leapmotor_mock_mode,
                "control_enabled": resolved_settings.control_enabled,
            }
        )

    return server


def build_http_app(
    server: MCPServer[AppContext],
    settings: Settings,
    *,
    streamable_http_path: str = "/mcp",
) -> ASGIApp:
    """Create the Starlette/ASGI app for Streamable HTTP, with optional Bearer token auth."""
    app: ASGIApp = server.streamable_http_app(
        streamable_http_path=streamable_http_path,
        host=settings.mcp_host,
    )
    token = settings.http_auth_token_value
    if token:
        logger.info("Streamable HTTP Bearer authentication ENABLED")
        app = BearerTokenAuthMiddleware(app, token)
    return app
