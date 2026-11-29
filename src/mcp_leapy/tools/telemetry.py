"""Read-only live telemetry MCP tools."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from ..client import LeapmotorService, LeapmotorServiceError
from ..formatting import (
    format_charge_status,
    format_climate_and_cabin,
    format_doors_windows_and_tires,
    format_location,
    format_software_info,
    format_vehicle_overview,
    format_vehicle_summary,
)
from ..geocoding import ReverseGeocoder

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)


def register_telemetry_tools(
    server: MCPServer[Any],
    service: LeapmotorService,
    geocoder: ReverseGeocoder,
) -> None:
    """Register all read-only telemetry tools on the MCP server."""

    @server.tool(
        title="List Leapmotor Vehicles",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def list_vehicles(force_refresh: bool = False) -> dict[str, Any]:
        """List all Leapmotor vehicles (B03X, B05, B10, C10, T03, etc.) linked to the account.

        Args:
            force_refresh: Bypass the local cache and fetch fresh data from the cloud API.
        """
        try:
            vehicles = await service.list_vehicles(force_refresh=force_refresh)
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        default_vin = service.settings.leapmotor_default_vin
        if not default_vin and len(vehicles) == 1:
            default_vin = vehicles[0].vin

        return {
            "count": len(vehicles),
            "mock_mode": service.settings.leapmotor_mock_mode,
            "control_enabled": service.settings.control_enabled,
            "vehicles": [
                format_vehicle_summary(vehicle, default_vin=default_vin) for vehicle in vehicles
            ],
        }

    @server.tool(
        title="Get Vehicle Overview",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_vehicle_overview(
        vin: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get a consolidated overview of a Leapmotor vehicle's live status.

        Returns battery state of charge, estimated range, charging state, location,
        odometer, cabin/outdoor temperatures, lock status, and tire health in a single call.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            force_refresh: Bypass the short status cache and query Leapmotor cloud immediately.
        """
        try:
            vehicle, status, from_cache = await service.get_vehicle_status(
                vin, force_refresh=force_refresh
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        address: dict[str, Any] | None = None
        if (
            geocoder.enabled
            and status.location.latitude is not None
            and status.location.longitude is not None
        ):
            address = await geocoder.reverse(status.location.latitude, status.location.longitude)

        return format_vehicle_overview(vehicle, status, from_cache=from_cache, address=address)

    @server.tool(
        title="Get Vehicle Location",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_location(
        vin: str | None = None,
        include_address: bool | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get the vehicle's GPS coordinates, map links, parked/driving state, and speed.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            include_address: Whether to reverse-geocode coordinates via OpenStreetMap Nominatim.
                Defaults to the server's LEAPMOTOR_REVERSE_GEOCODE setting (false by default).
            force_refresh: Bypass the short status cache and query Leapmotor cloud immediately.
        """
        try:
            vehicle, status, from_cache = await service.get_vehicle_status(
                vin, force_refresh=force_refresh
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        should_geocode = geocoder.enabled if include_address is None else include_address
        address: dict[str, Any] | None = None
        if (
            should_geocode
            and status.location.latitude is not None
            and status.location.longitude is not None
        ):
            if geocoder.enabled:
                address = await geocoder.reverse(
                    status.location.latitude, status.location.longitude
                )
            else:
                temp_geocoder = ReverseGeocoder(enabled=True)
                try:
                    address = await temp_geocoder.reverse(
                        status.location.latitude, status.location.longitude
                    )
                finally:
                    await temp_geocoder.close()

        return format_location(vehicle, status, from_cache=from_cache, address=address)

    @server.tool(
        title="Get Charge & Battery Status",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_charge_status(
        vin: str | None = None,
        include_schedule: bool = False,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get live battery SoC, range, charging power, plug type, and charge plan.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            include_schedule: Also query the vehicle's detailed charge schedule endpoint.
            force_refresh: Bypass the short status cache and query Leapmotor cloud immediately.
        """
        try:
            vehicle, status, from_cache = await service.get_vehicle_status(
                vin, force_refresh=force_refresh
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        schedule: dict[str, Any] | None = None
        if include_schedule:
            schedule = await service.get_charge_schedule(vehicle)

        return format_charge_status(vehicle, status, from_cache=from_cache, schedule=schedule)

    @server.tool(
        title="Get Climate & Cabin Status",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_climate_and_cabin(
        vin: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get cabin/outdoor temperatures, AC state, defrost, and seat/steering heating levels.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            force_refresh: Bypass the short status cache and query Leapmotor cloud immediately.
        """
        try:
            vehicle, status, from_cache = await service.get_vehicle_status(
                vin, force_refresh=force_refresh
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return format_climate_and_cabin(vehicle, status, from_cache=from_cache)

    @server.tool(
        title="Get Doors, Windows & Tire Pressure",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_doors_windows_and_tires(
        vin: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get lock status, door/trunk states, windows, TPMS tire pressures, and security state.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            force_refresh: Bypass the short status cache and query Leapmotor cloud immediately.
        """
        try:
            vehicle, status, from_cache = await service.get_vehicle_status(
                vin, force_refresh=force_refresh
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return format_doors_windows_and_tires(vehicle, status, from_cache=from_cache)

    @server.tool(
        title="Get Vehicle Software & OTA Info",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_software_info(vin: str | None = None) -> dict[str, Any]:
        """Get the vehicle's installed firmware version and any pending OTA update details.

        Note: Only available to the primary owner account (shared accounts do not have permission).

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
        """
        try:
            vehicle, info = await service.get_software_info(vin)
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return format_software_info(vehicle, info, language=service.settings.leapmotor_language)
