"""Read-only efficiency, consumption breakdown, and charging history MCP tools."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from ..client import LeapmotorService, LeapmotorServiceError
from ..formatting import format_charging_history, format_efficiency_and_consumption

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)


def _resolve_date_window(
    *,
    days: int,
    start_date: str | None,
    end_date: str | None,
    max_days: int,
) -> tuple[date, date]:
    """Parse optional YYYY-MM-DD bounds or compute a trailing N-day window."""
    if days < 1 or days > max_days:
        raise ToolError(f"`days` must be between 1 and {max_days}, got {days}.")

    today = datetime.now(UTC).date()
    try:
        resolved_end = date.fromisoformat(end_date) if end_date else today
        resolved_start = (
            date.fromisoformat(start_date)
            if start_date
            else resolved_end - timedelta(days=days - 1)
        )
    except ValueError as exc:
        raise ToolError("Dates must use ISO format YYYY-MM-DD (e.g. '2026-11-01').") from exc

    if resolved_start > resolved_end:
        raise ToolError(
            f"`start_date` ({resolved_start.isoformat()}) cannot be after "
            f"`end_date` ({resolved_end.isoformat()})."
        )
    if (resolved_end - resolved_start).days + 1 > max_days:
        raise ToolError(f"Date window cannot exceed {max_days} days.")

    return resolved_start, resolved_end


def register_analytics_tools(server: MCPServer[Any], service: LeapmotorService) -> None:
    """Register historical efficiency and charging analytics tools."""

    @server.tool(
        title="Get Efficiency & Energy Consumption",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_efficiency_and_consumption(
        vin: str | None = None,
        days: int = 7,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Analyze driving efficiency (kWh/100km, km/kWh), daily distance, and energy split.

        Combines Leapmotor mileage/energy history, category breakdown (driving vs. A/C vs. other),
        and multi-week efficiency trends.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            days: Trailing days to analyze (1-90, default 7). Ignored if start_date is set.
            start_date: Optional inclusive start date in YYYY-MM-DD format.
            end_date: Optional inclusive end date in YYYY-MM-DD format (defaults to today UTC).
        """
        resolved_start, resolved_end = _resolve_date_window(
            days=days,
            start_date=start_date,
            end_date=end_date,
            max_days=90,
        )
        start_dt = datetime.combine(resolved_start, time.min, tzinfo=UTC)
        end_dt = datetime.combine(resolved_end, time.max, tzinfo=UTC)

        try:
            vehicle, history, breakdown, weekly_rank, warnings = await service.get_efficiency_data(
                vin, start=start_dt, end=end_dt
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return format_efficiency_and_consumption(
            vehicle,
            start_date=resolved_start,
            end_date=resolved_end,
            history=history,
            breakdown=breakdown,
            weekly_rank=weekly_rank,
            warnings=warnings,
        )

    @server.tool(
        title="Get Charging History",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def get_charging_history(
        vin: str | None = None,
        days: int = 30,
        start_date: str | None = None,
        end_date: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Get historical AC and DC charging sessions and summary totals over a date range.

        Args:
            vin: Optional vehicle VIN. Omit to use the default or sole vehicle on the account.
            days: Trailing days to query (1-365, default 30). Ignored if start_date is set.
            start_date: Optional inclusive start date in YYYY-MM-DD format.
            end_date: Optional inclusive end date in YYYY-MM-DD format (defaults to today UTC).
            timezone: Optional timezone string (e.g. 'GMT+01:00'). Defaults to LEAPMOTOR_TIMEZONE.
        """
        resolved_start, resolved_end = _resolve_date_window(
            days=days,
            start_date=start_date,
            end_date=end_date,
            max_days=365,
        )
        tz = timezone or service.settings.leapmotor_timezone

        try:
            vehicle, records = await service.get_charging_history(
                vin,
                start_date=resolved_start,
                end_date=resolved_end,
                timezone=tz,
            )
        except LeapmotorServiceError as exc:
            raise ToolError(str(exc)) from exc

        return format_charging_history(
            vehicle,
            records,
            start_date=resolved_start,
            end_date=resolved_end,
            timezone=tz,
        )
