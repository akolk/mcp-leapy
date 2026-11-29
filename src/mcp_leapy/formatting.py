"""Defensive telemetry serializers and EV efficiency / charging analytics."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any

from leapmotor_api import (
    ChargeRecord,
    ChargeType,
    ConsumptionBreakdown,
    ConsumptionWeeklyRank,
    MileageEnergyHistory,
    SoftwareInfo,
    SoftwareVersion,
    Vehicle,
    VehicleStatus,
)


def _enum_name(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        return value.name.lower()
    return str(value)


def _iso_dt(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _as_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _parse_optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_efficiency_metrics(
    distance_km: float | None, energy_kwh: float | None
) -> dict[str, float | None]:
    """Compute kWh/100km, Wh/km, and km/kWh safely without dividing by zero."""
    if distance_km is None or energy_kwh is None or distance_km <= 0 or energy_kwh < 0:
        return {
            "kwh_per_100km": None,
            "wh_per_km": None,
            "km_per_kwh": None,
        }
    kwh_per_100km = round((energy_kwh / distance_km) * 100.0, 2)
    wh_per_km = round((energy_kwh / distance_km) * 1000.0, 1)
    km_per_kwh = round(distance_km / energy_kwh, 2) if energy_kwh > 0 else None
    return {
        "kwh_per_100km": kwh_per_100km,
        "wh_per_km": wh_per_km,
        "km_per_kwh": km_per_kwh,
    }


def format_vehicle_summary(vehicle: Vehicle, *, default_vin: str | None = None) -> dict[str, Any]:
    """Serialize a `Vehicle` into an LLM-friendly dictionary."""
    return {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "nickname": vehicle.vehicle_nickname or vehicle.user_nickname,
        "plate_number": vehicle.plate_number,
        "color": vehicle.out_color,
        "year": vehicle.year,
        "is_shared": vehicle.is_shared,
        "is_default": bool(default_vin and vehicle.vin.upper() == default_vin.upper()),
    }


def format_location(
    vehicle: Vehicle,
    status: VehicleStatus,
    *,
    from_cache: bool,
    address: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize vehicle GPS location, motion state, map links, and optional address."""
    loc = status.location
    driving = status.driving
    lat = loc.latitude
    lon = loc.longitude

    maps_urls: dict[str, str] | None = None
    if lat is not None and lon is not None:
        maps_urls = {
            "google_maps": f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}",
            "openstreetmap": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}",
        }

    coordinate_sign_reliable: bool | None = None
    if loc.latitude_signed is not None or loc.longitude_signed is not None:
        coordinate_sign_reliable = bool(
            loc.latitude_signed is not False and loc.longitude_signed is not False
        )

    result: dict[str, Any] = {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "collected_at": _iso_dt(status.collect_time),
        "from_cache": from_cache,
        "coordinates": {
            "latitude": lat,
            "longitude": lon,
            "sign_verified": coordinate_sign_reliable,
        },
        "maps_urls": maps_urls,
        "motion": {
            "is_parked": status.is_parked,
            "is_driving": status.is_driving,
            "speed_kmh": driving.speed,
            "gear": _enum_name(driving.gear_status),
            "odometer_km": driving.total_mileage,
        },
    }
    if address is not None:
        result["address"] = address
    elif lat is None or lon is None:
        result["note"] = "GPS coordinates were not reported in the latest vehicle telemetry."
    return result


def format_charge_status(
    vehicle: Vehicle,
    status: VehicleStatus,
    *,
    from_cache: bool,
    schedule: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize battery state of charge, range, charging power, plug type, and schedule."""
    bat = status.battery
    driving = status.driving
    plan = bat.charge_plan

    plug_type: str | None = None
    if bat.is_charge_fast_gun_insert:
        plug_type = "dc_fast"
    elif bat.is_charge_slow_gun_insert:
        plug_type = "ac_slow"
    elif status.is_plugged:
        plug_type = "connected"
    else:
        plug_type = "unplugged"

    charge_plan_data = {
        "soc_limit_percent": plan.soc_setting,
        "schedule_enabled": _as_bool(plan.enabled),
        "start_time": plan.start,
        "end_time": plan.end,
        "cycles": plan.cycles,
    }

    result: dict[str, Any] = {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "collected_at": _iso_dt(status.collect_time),
        "from_cache": from_cache,
        "battery": {
            "soc_percent": bat.soc,
            "precise_soc_percent": bat.precise_soc,
            "remaining_energy_kwh": bat.dump_energy_kwh,
            "expected_range_km": bat.expected_mileage,
            "live_remaining_range_km": driving.live_remaining_range,
            "max_range_km": driving.max_range,
            "min_battery_temp_c": bat.min_battery_temp,
            "voltage_v": bat.battery_voltage,
            "current_a": bat.battery_current,
            "battery_power_kw": bat.battery_power,
            "healthy_charging_enabled": _as_bool(bat.healthy_charge_enabled),
        },
        "charging": {
            "state": _enum_name(bat.charge_state),
            "is_plugged": status.is_plugged,
            "plug_type": plug_type,
            "is_charging": status.is_charging,
            "is_regening": status.is_regening,
            "charging_power_kw": bat.charging_power_kw,
            "discharging_power_kw": bat.discharging_power_kw,
            "estimated_time_remaining_min": bat.charge_remain_time,
            "charge_plan": charge_plan_data,
        },
    }

    # Include REEV/hybrid fuel range fields only when populated
    if bat.expected_fuel_mileage is not None or bat.expected_combined_mileage is not None:
        result["battery"]["expected_fuel_range_km"] = bat.expected_fuel_mileage
        result["battery"]["expected_combined_range_km"] = bat.expected_combined_mileage

    if schedule:
        result["charging"]["schedule_details"] = schedule

    return result


def format_climate_and_cabin(
    vehicle: Vehicle, status: VehicleStatus, *, from_cache: bool
) -> dict[str, Any]:
    """Serialize cabin climate, temperatures, defrost, and seat/steering comfort."""
    c = status.climate
    seat = status.seat_comfort
    sec = status.security

    return {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "collected_at": _iso_dt(status.collect_time),
        "from_cache": from_cache,
        "climate": {
            "ac_on": c.ac_switch,
            "target_temp_c": c.ac_setting,
            "target_temp_right_c": c.ac_setting_right,
            "interior_temp_c": c.interior_temp,
            "outdoor_temp_c": c.outdoor_temp,
            "fan_level": c.ac_air_volume,
            "operate_mode": _enum_name(c.ac_operate_mode),
            "hvac_mode": _enum_name(c.climate_mode),
            "direction": _enum_name(c.ac_cooling_and_heating),
            "recirculation": _enum_name(c.recirculation_mode),
            "windshield_defrost_active": c.is_windshield_defrost_active,
            "rear_window_heating": _as_bool(c.rear_window_heating),
            "rapid_cooling": _as_bool(c.rapid_cooling),
            "rapid_heating": _as_bool(c.rapid_heating),
        },
        "comfort": {
            "driver_seat_heating_level": seat.driver_seat_heating,
            "driver_seat_ventilation_level": seat.driver_seat_ventilation,
            "passenger_seat_heating_level": seat.passenger_seat_heating,
            "passenger_seat_ventilation_level": seat.passenger_seat_ventilation,
            "steering_wheel_heating": _as_bool(seat.steering_wheel_heating),
            "left_mirror_heating": _as_bool(sec.left_mirror_heating),
            "right_mirror_heating": _as_bool(sec.right_mirror_heating),
        },
    }


def format_doors_windows_and_tires(
    vehicle: Vehicle, status: VehicleStatus, *, from_cache: bool
) -> dict[str, Any]:
    """Serialize locks, doors, windows, TPMS tire pressures, security, and ignition."""
    d = status.doors
    w = status.windows
    t = status.tires
    sec = status.security
    ign = status.ignition

    return {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "collected_at": _iso_dt(status.collect_time),
        "from_cache": from_cache,
        "doors": {
            "is_locked": status.is_locked,
            "driver_door_open": d.lbcm_driver_door_status,
            "passenger_door_open": d.rbcm_driver_door_status,
            "rear_left_door_open": d.lbcm_left_rear_door_status,
            "rear_right_door_open": d.rbcm_right_rear_door_status,
            "trunk_open": d.bbcm_back_door_status,
        },
        "windows": {
            "front_left_percent": w.left_front_window_percent,
            "front_right_percent": w.right_front_window_percent,
            "rear_left_percent": w.left_rear_window_percent,
            "rear_right_percent": w.right_rear_window_percent,
            "front_left_open": w.driver_window_status,
            "front_right_open": w.right_front_window_status,
            "rear_left_open": w.left_rear_window_status,
            "rear_right_open": w.right_rear_window_status,
            "sunshade_position": w.sun_shade,
            "roof_opening": sec.roof_opening,
        },
        "tires": {
            "all_ok": t.all_ok,
            "pressure_bar": t.all_bar,
            "pressure_psi": t.all_psi,
            "sensor_states": {
                "front_left": t.front_left_state,
                "front_right": t.front_right_state,
                "rear_left": t.rear_left_state,
                "rear_right": t.rear_right_state,
            },
        },
        "security_and_ignition": {
            "anti_theft_active": sec.is_security_active,
            "sentry_mode": _as_bool(sec.sentry_mode),
            "ignition_on1": ign.bcm_key_position_on1,
            "ignition_on2": ign.bcm_key_position_on2,
            "ignition_on3_ready": ign.bcm_key_position_on3,
        },
    }


def format_vehicle_overview(
    vehicle: Vehicle,
    status: VehicleStatus,
    *,
    from_cache: bool,
    address: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a concise, all-in-one snapshot ideal for general vehicle questions."""
    loc = status.location
    bat = status.battery
    driving = status.driving
    climate = status.climate
    tires = status.tires

    overview: dict[str, Any] = {
        "vehicle": format_vehicle_summary(vehicle),
        "collected_at": _iso_dt(status.collect_time),
        "from_cache": from_cache,
        "battery_and_charging": {
            "soc_percent": bat.soc,
            "precise_soc_percent": bat.precise_soc,
            "expected_range_km": bat.expected_mileage,
            "live_remaining_range_km": driving.live_remaining_range,
            "remaining_energy_kwh": bat.dump_energy_kwh,
            "charge_state": _enum_name(bat.charge_state),
            "is_plugged": status.is_plugged,
            "is_charging": status.is_charging,
            "charging_power_kw": bat.charging_power_kw,
            "estimated_time_remaining_min": bat.charge_remain_time,
            "soc_limit_percent": bat.charge_plan.soc_setting,
        },
        "driving_and_location": {
            "is_parked": status.is_parked,
            "is_driving": status.is_driving,
            "speed_kmh": driving.speed,
            "odometer_km": driving.total_mileage,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "google_maps_url": (
                f"https://www.google.com/maps?q={loc.latitude:.6f},{loc.longitude:.6f}"
                if loc.latitude is not None and loc.longitude is not None
                else None
            ),
        },
        "climate": {
            "ac_on": climate.ac_switch,
            "interior_temp_c": climate.interior_temp,
            "outdoor_temp_c": climate.outdoor_temp,
            "target_temp_c": climate.ac_setting,
        },
        "security_and_health": {
            "is_locked": status.is_locked,
            "trunk_open": status.doors.bbcm_back_door_status,
            "tires_all_ok": tires.all_ok,
            "tire_pressure_bar": tires.all_bar,
            "sentry_mode": _as_bool(status.security.sentry_mode),
        },
    }
    if address is not None:
        overview["driving_and_location"]["address"] = address.get("display_name")
    return overview


def format_charging_history(
    vehicle: Vehicle,
    records: list[ChargeRecord],
    *,
    start_date: date,
    end_date: date,
    timezone: str,
) -> dict[str, Any]:
    """Format charging sessions with AC/DC summary statistics."""
    ac_sessions = 0
    dc_sessions = 0
    ac_energy_kwh = 0.0
    dc_energy_kwh = 0.0
    total_duration_seconds = 0
    sessions: list[dict[str, Any]] = []

    for rec in records:
        energy = float(rec.energy_kwh or 0.0)
        duration_sec = rec.duration_seconds
        if duration_sec is not None and duration_sec > 0:
            total_duration_seconds += duration_sec

        if rec.is_fast_charge or rec.charge_type == ChargeType.DC:
            dc_sessions += 1
            dc_energy_kwh += energy
            charge_type_label = "DC"
        else:
            ac_sessions += 1
            ac_energy_kwh += energy
            charge_type_label = "AC"

        avg_power_kw: float | None = None
        if duration_sec and duration_sec > 0 and energy > 0:
            avg_power_kw = round(energy / (duration_sec / 3600.0), 2)

        lat = _parse_optional_float(rec.latitude)
        lon = _parse_optional_float(rec.longitude)
        sessions.append(
            {
                "started_at": _iso_dt(rec.start_datetime),
                "ended_at": _iso_dt(rec.end_datetime),
                "duration_minutes": round(duration_sec / 60.0, 1)
                if duration_sec is not None
                else None,
                "charge_type": charge_type_label,
                "is_fast_charge": charge_type_label == "DC",
                "energy_kwh": round(energy, 2),
                "average_power_kw": avg_power_kw,
                "location": (
                    {"latitude": lat, "longitude": lon}
                    if lat is not None and lon is not None
                    else None
                ),
            }
        )

    total_sessions = len(records)
    total_energy_kwh = round(ac_energy_kwh + dc_energy_kwh, 2)
    avg_energy_per_session = (
        round(total_energy_kwh / total_sessions, 2) if total_sessions > 0 else None
    )

    return {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "window": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "timezone": timezone,
        },
        "summary": {
            "session_count": total_sessions,
            "total_energy_kwh": total_energy_kwh,
            "average_energy_per_session_kwh": avg_energy_per_session,
            "total_charging_hours": round(total_duration_seconds / 3600.0, 2),
            "ac_sessions": ac_sessions,
            "ac_energy_kwh": round(ac_energy_kwh, 2),
            "dc_fast_sessions": dc_sessions,
            "dc_fast_energy_kwh": round(dc_energy_kwh, 2),
        },
        "sessions": sessions,
    }


def format_efficiency_and_consumption(
    vehicle: Vehicle,
    *,
    start_date: date,
    end_date: date,
    history: MileageEnergyHistory | None,
    breakdown: ConsumptionBreakdown | None,
    weekly_rank: ConsumptionWeeklyRank | None,
    warnings: list[str],
) -> dict[str, Any]:
    """Combine mileage, energy breakdown, and weekly efficiency into one analytics payload."""
    result: dict[str, Any] = {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "window": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        },
    }

    window_distance_km: float | None = None
    window_energy_kwh: float | None = None

    if history is not None:
        daily_rows: list[dict[str, Any]] = []
        daily_energy_sum = 0.0
        has_daily_energy = False

        for d in history.days:
            if d.energy_kwh is not None:
                daily_energy_sum += d.energy_kwh
                has_daily_energy = True
            daily_rows.append(
                {
                    "day": d.day,
                    "distance_km": d.mileage_km,
                    "energy_kwh": d.energy_kwh,
                    "odometer_km": d.odometer_km,
                    "efficiency": compute_efficiency_metrics(d.mileage_km, d.energy_kwh),
                }
            )

        window_distance_km = history.window_mileage_km
        if window_distance_km is None and history.days:
            window_distance_km = round(
                sum(d.mileage_km for d in history.days if d.mileage_km is not None), 2
            )

        # Prefer precise breakdown total if available; otherwise sum of daily figures
        if breakdown is not None and breakdown.total_ec > 0:
            window_energy_kwh = breakdown.total_ec
        elif has_daily_energy:
            window_energy_kwh = round(daily_energy_sum, 2)

        lifetime_efficiency = compute_efficiency_metrics(
            history.total_mileage_km, history.total_energy_kwh
        )
        result["lifetime"] = {
            "total_mileage_km": history.total_mileage_km,
            "total_energy_kwh": history.total_energy_kwh,
            "delivery_days": history.delivery_days,
            "average_efficiency": lifetime_efficiency,
            "note": "Lifetime total_energy_kwh includes parked/standby consumption.",
        }
        result["daily_breakdown"] = daily_rows
    elif breakdown is not None:
        window_energy_kwh = breakdown.total_ec

    result["window_summary"] = {
        "distance_km": window_distance_km,
        "energy_kwh": window_energy_kwh,
        "efficiency": compute_efficiency_metrics(window_distance_km, window_energy_kwh),
    }

    if breakdown is not None:
        total = breakdown.total_ec
        result["consumption_breakdown"] = {
            "total_kwh": total,
            "driving_kwh": breakdown.driver_ec,
            "climate_ac_kwh": breakdown.ac_ec,
            "other_kwh": breakdown.other_ec,
            "driving_percent": round((breakdown.driver_ec / total) * 100.0, 1)
            if total > 0
            else None,
            "climate_ac_percent": round((breakdown.ac_ec / total) * 100.0, 1)
            if total > 0
            else None,
            "other_percent": round((breakdown.other_ec / total) * 100.0, 1) if total > 0 else None,
        }

    if weekly_rank is not None:
        result["weekly_efficiency_trend"] = {
            "rank_percentile": weekly_rank.rank.rank,
            "recent_kwh_per_100km": weekly_rank.rank.hundred_km_ec,
            "weeks": [
                {
                    "week_start": w.week_start,
                    "week_end": w.week_end,
                    "kwh_per_100km": w.hundred_km_ec,
                    "kwh_per_100mi": w.hundred_mi_kwh_ec,
                }
                for w in weekly_rank.weekly
            ],
        }

    if warnings:
        result["warnings"] = warnings

    return result


def _format_software_version(
    version: SoftwareVersion | None, language: str
) -> dict[str, Any] | None:
    if version is None:
        return None
    notes = [
        {"title": note.title, "content": note.content}
        for note in version.release_notes_for(language)
    ]
    return {
        "version": version.version,
        "installed_at": _iso_dt(version.install_datetime),
        "package_count": len(version.packages),
        "download_size_mb": round(version.download_size / (1024 * 1024), 2)
        if version.download_size > 0
        else 0.0,
        "release_notes": notes,
    }


def format_software_info(
    vehicle: Vehicle, info: SoftwareInfo, *, language: str = "en-GB"
) -> dict[str, Any]:
    """Serialize installed firmware version and any pending OTA update."""
    return {
        "vin": vehicle.vin,
        "model": vehicle.car_type,
        "update_available": info.update_available,
        "current_version": _format_software_version(info.current_version, language),
        "pending_update": _format_software_version(info.new_version, language),
    }
