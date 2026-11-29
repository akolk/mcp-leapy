"""Tests for telemetry formatting, efficiency math, and charging aggregation."""

from __future__ import annotations

from datetime import date

from leapmotor_api import Vehicle, VehicleStatus

from mcp_leapy.formatting import (
    compute_efficiency_metrics,
    format_charging_history,
    format_efficiency_and_consumption,
    format_location,
)

from .conftest import make_charge_page, make_efficiency_inputs


def test_compute_efficiency_metrics_normal_and_zero_distance() -> None:
    metrics = compute_efficiency_metrics(200.0, 34.0)
    assert metrics["kwh_per_100km"] == 17.0
    assert metrics["wh_per_km"] == 170.0
    assert metrics["km_per_kwh"] == 5.88

    # Division-by-zero and missing values are handled safely
    assert compute_efficiency_metrics(0.0, 10.0) == {
        "kwh_per_100km": None,
        "wh_per_km": None,
        "km_per_kwh": None,
    }
    assert compute_efficiency_metrics(None, 10.0)["kwh_per_100km"] is None
    assert compute_efficiency_metrics(100.0, None)["kwh_per_100km"] is None


def test_format_efficiency_and_consumption_computes_split_and_zero_day(
    sample_b05_vehicle: Vehicle,
) -> None:
    history, breakdown, weekly_rank = make_efficiency_inputs()
    payload = format_efficiency_and_consumption(
        sample_b05_vehicle,
        start_date=date(2026, 11, 27),
        end_date=date(2026, 11, 29),
        history=history,
        breakdown=breakdown,
        weekly_rank=weekly_rank,
        warnings=[],
    )

    assert payload["window_summary"]["distance_km"] == 200.0
    assert payload["window_summary"]["energy_kwh"] == 34.0
    assert payload["window_summary"]["efficiency"]["kwh_per_100km"] == 17.0

    # Zero-distance day does not crash
    zero_day = payload["daily_breakdown"][1]
    assert zero_day["distance_km"] == 0.0
    assert zero_day["efficiency"]["kwh_per_100km"] is None

    # Consumption breakdown percentages sum properly
    cb = payload["consumption_breakdown"]
    assert cb["total_kwh"] == 34.0
    assert cb["driving_percent"] == 76.5
    assert cb["climate_ac_percent"] == 14.7
    assert cb["other_percent"] == 8.8

    assert payload["weekly_efficiency_trend"]["rank_percentile"] == "80%"


def test_format_charging_history_ac_dc_aggregation(sample_b05_vehicle: Vehicle) -> None:
    page = make_charge_page()
    payload = format_charging_history(
        sample_b05_vehicle,
        page.records,
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        timezone="GMT+01:00",
    )

    summary = payload["summary"]
    assert summary["session_count"] == 2
    assert summary["total_energy_kwh"] == 62.0
    assert summary["average_energy_per_session_kwh"] == 31.0
    assert summary["total_charging_hours"] == 4.5
    assert summary["ac_sessions"] == 1
    assert summary["ac_energy_kwh"] == 22.0
    assert summary["dc_fast_sessions"] == 1
    assert summary["dc_fast_energy_kwh"] == 40.0

    # DC fast session: 40 kWh in 0.5h = 80 kW average
    dc_session = payload["sessions"][1]
    assert dc_session["charge_type"] == "DC"
    assert dc_session["average_power_kw"] == 80.0


def test_format_location_handles_missing_coordinates(
    sample_b05_vehicle: Vehicle,
    sample_minimal_status: VehicleStatus,
) -> None:
    payload = format_location(sample_b05_vehicle, sample_minimal_status, from_cache=False)
    assert payload["coordinates"]["latitude"] is None
    assert payload["maps_urls"] is None
    assert "note" in payload
