"""Opt-in remote control MCP tools (only registered when enabled + PIN configured)."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from ..client import LeapmotorService, LeapmotorServiceError

_CONTROL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)

_DESTRUCTIVE_CONTROL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=True,
)


def register_control_tools(server: MCPServer[Any], service: LeapmotorService) -> None:
    """Register remote vehicle control tools.

    Caller must ensure `service.settings.control_enabled` is True before calling.
    """

    @server.tool(
        title="Control Vehicle Climate",
        annotations=_CONTROL_ANNOTATIONS,
    )
    async def control_climate(
        action: Literal[
            "ac_on",
            "ac_off",
            "quick_cool",
            "quick_heat",
            "windshield_defrost",
            "steering_wheel_heat_on",
            "steering_wheel_heat_off",
        ],
        vin: str | None = None,
        target_temp_c: int | None = None,
    ) -> dict[str, Any]:
        """Control vehicle cabin climate, defrost, or steering wheel heating.

        Args:
            action: Climate command to execute.
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            target_temp_c: Optional target temperature in Celsius (16-32) when using `ac_on`.
        """
        if target_temp_c is not None and not (16 <= target_temp_c <= 32):
            raise ToolError(f"`target_temp_c` must be between 16 and 32°C, got {target_temp_c}.")

        ac_on_kwargs: dict[str, Any] = (
            {"params": {"temperature": str(target_temp_c)}} if target_temp_c is not None else {}
        )
        method_map: dict[str, tuple[str, dict[str, Any]]] = {
            "ac_on": ("ac_on", ac_on_kwargs),
            "ac_off": ("ac_off", {}),
            "quick_cool": ("quick_cool", {}),
            "quick_heat": ("quick_heat", {}),
            "windshield_defrost": ("windshield_defrost", {}),
            "steering_wheel_heat_on": ("steering_wheel_heat_on", {}),
            "steering_wheel_heat_off": ("steering_wheel_heat_off", {}),
        }
        method_name, kwargs = method_map[action]

        try:
            vehicle, response = await service.execute_control(
                vin, f"climate:{action}", method_name, **kwargs
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return {
            "vin": vehicle.vin,
            "model": vehicle.car_type,
            "action": action,
            "target_temp_c": target_temp_c,
            "response": response,
        }

    @server.tool(
        title="Control Vehicle Charging",
        annotations=_CONTROL_ANNOTATIONS,
    )
    async def control_charging(
        action: Literal[
            "start",
            "stop",
            "preheat_on",
            "preheat_off",
            "healthy_charging_on",
            "healthy_charging_off",
            "set_limit",
        ],
        vin: str | None = None,
        charge_limit_percent: int | None = None,
    ) -> dict[str, Any]:
        """Start/stop charging, toggle battery preheating or healthy charging, or set SoC limit.

        Args:
            action: Charging command to execute.
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            charge_limit_percent: Target SoC limit (50-100), required when `action="set_limit"`.
        """
        if action == "set_limit":
            if charge_limit_percent is None or not (50 <= charge_limit_percent <= 100):
                raise ToolError(
                    "`charge_limit_percent` (50-100) is required when action is 'set_limit'."
                )
            method_name = "set_charge_limit"
            kwargs: dict[str, Any] = {"charge_limit_percent": charge_limit_percent}
        else:
            method_map = {
                "start": "start_charging",
                "stop": "stop_charging",
                "preheat_on": "battery_preheat",
                "preheat_off": "battery_preheat_off",
                "healthy_charging_on": "healthy_charging_on",
                "healthy_charging_off": "healthy_charging_off",
            }
            method_name = method_map[action]
            kwargs = {}

        try:
            vehicle, response = await service.execute_control(
                vin, f"charging:{action}", method_name, **kwargs
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return {
            "vin": vehicle.vin,
            "model": vehicle.car_type,
            "action": action,
            "charge_limit_percent": charge_limit_percent,
            "response": response,
        }

    @server.tool(
        title="Control Vehicle Door Locks",
        annotations=_DESTRUCTIVE_CONTROL_ANNOTATIONS,
    )
    async def control_locks(
        action: Literal["lock", "unlock"],
        vin: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Lock or unlock the vehicle doors.

        For safety, unlocking requires explicitly setting `confirm=True`.

        Args:
            action: Either `"lock"` or `"unlock"`.
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            confirm: Must be True when `action="unlock"` to prevent accidental unlocking.
        """
        if action == "unlock" and not confirm:
            raise ToolError(
                "Unlocking the vehicle requires explicit confirmation (`confirm=True`)."
            )

        method_name = "lock_vehicle" if action == "lock" else "unlock_vehicle"
        try:
            vehicle, response = await service.execute_control(
                vin, f"locks:{action}", method_name
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return {
            "vin": vehicle.vin,
            "model": vehicle.car_type,
            "action": action,
            "response": response,
        }

    @server.tool(
        title="Find Vehicle (Horn & Lights)",
        annotations=_CONTROL_ANNOTATIONS,
    )
    async def find_vehicle(vin: str | None = None) -> dict[str, Any]:
        """Trigger the vehicle's horn and lights to help locate it in a parking area.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
        """
        try:
            vehicle, response = await service.execute_control(vin, "find_vehicle", "find_vehicle")
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return {
            "vin": vehicle.vin,
            "model": vehicle.car_type,
            "action": "find_vehicle",
            "response": response,
        }
