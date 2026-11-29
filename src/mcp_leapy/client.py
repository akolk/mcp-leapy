"""Leapmotor API service wrapper with lazy auth, TTL caching, and mock backend."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from leapmotor_api import (
    AcOperateMode,
    BatteryStatus,
    ChargeDailyDetailPage,
    ChargePlan,
    ChargeRecord,
    ChargeState,
    ChargeType,
    ClimateStatus,
    ConnectivityStatus,
    ConsumptionBreakdown,
    ConsumptionRank,
    ConsumptionWeeklyRank,
    DailyMileageEnergy,
    DoorStatus,
    DrivingStatus,
    GearStatus,
    HemisphereGuard,
    HvacDirection,
    HvacMode,
    IgnitionStatus,
    LeapmotorApiClient,
    LeapmotorApiError,
    LeapmotorAuthError,
    LeapmotorMissingAppCertError,
    LeapmotorPermissionError,
    LocationStatus,
    MileageEnergyHistory,
    RecirculationMode,
    SeatComfortStatus,
    SecurityStatus,
    SoftwareInfo,
    SoftwareReleaseNote,
    SoftwareVersion,
    TirePressure,
    Vehicle,
    VehicleAbility,
    VehicleRight,
    VehicleSecurityState,
    VehicleStatus,
    WeeklyConsumption,
    WindowStatus,
    WindshieldDefrostState,
)
from leapmotor_api.async_client import AsyncLeapmotorApiClient

from .config import Settings

logger = logging.getLogger(__name__)


class LeapmotorServiceError(RuntimeError):
    """Human-friendly error surfaced to MCP tool callers."""


class LeapmotorBackend(Protocol):
    """Minimal async interface required from `AsyncLeapmotorApiClient` or a mock backend."""

    async def login(self) -> None: ...
    async def close(self) -> None: ...
    async def get_vehicle_list(self) -> list[Vehicle]: ...
    async def get_vehicle_status(self, vehicle: Vehicle) -> VehicleStatus: ...
    async def get_charge_schedule(self, vin: str) -> dict[str, Any]: ...
    async def get_charging_daily_detail(
        self,
        vin: str,
        *,
        start_time: date,
        end_time: date,
        timezone: str = "GMT+00:00",
        page_num: int = 1,
        page_size: int = 10,
    ) -> ChargeDailyDetailPage: ...
    async def get_mileage_energy_history(
        self, vehicle: Vehicle, *, start: datetime, end: datetime
    ) -> MileageEnergyHistory: ...
    async def get_consumption_breakdown(
        self, vehicle: Vehicle, *, start: datetime, end: datetime
    ) -> ConsumptionBreakdown: ...
    async def get_consumption_weekly_rank(self, vehicle: Vehicle) -> ConsumptionWeeklyRank: ...
    async def get_software_info(self, vehicle: Vehicle) -> SoftwareInfo: ...

    # Remote control actions
    async def lock_vehicle(self, vin: str) -> dict[str, Any]: ...
    async def unlock_vehicle(self, vin: str) -> dict[str, Any]: ...
    async def find_vehicle(self, vin: str) -> dict[str, Any]: ...
    async def ac_on(self, vin: str, *, params: dict[str, str] | None = None) -> dict[str, Any]: ...
    async def ac_off(self, vin: str) -> dict[str, Any]: ...
    async def quick_cool(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]: ...
    async def quick_heat(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]: ...
    async def windshield_defrost(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]: ...
    async def steering_wheel_heat_on(self, vin: str) -> dict[str, Any]: ...
    async def steering_wheel_heat_off(self, vin: str) -> dict[str, Any]: ...
    async def start_charging(self, vin: str) -> dict[str, Any]: ...
    async def stop_charging(self, vin: str) -> dict[str, Any]: ...
    async def battery_preheat(self, vin: str) -> dict[str, Any]: ...
    async def battery_preheat_off(self, vin: str) -> dict[str, Any]: ...
    async def healthy_charging_on(self, vin: str) -> dict[str, Any]: ...
    async def healthy_charging_off(self, vin: str) -> dict[str, Any]: ...
    async def set_charge_limit(self, vin: str, charge_limit_percent: int) -> dict[str, Any]: ...


@dataclass(slots=True)
class _CacheEntry[T]:
    value: T
    expires_at: float


class MockLeapmotorClient:
    """In-memory mock Leapmotor backend with realistic B10 data for offline testing."""

    def __init__(self) -> None:
        self._logged_in = False
        self._vehicles: list[Vehicle] = [
            Vehicle(
                vin="LFZ1B10MOCK000001",
                car_type="B10",
                email="demo@example.com",
                plate_number="EV-B10-42",
                car_id="mock-car-1",
                user_nickname="Demo Driver",
                vehicle_nickname="My Leapmotor B10",
                out_color="Starry Night Blue",
                is_shared=False,
                year=2026,
                rights=[
                    VehicleRight.LOCK,
                    VehicleRight.FIND_CAR,
                    VehicleRight.CLIMATE,
                    VehicleRight.QUICK_CLIMATE,
                    VehicleRight.BATTERY_PREHEAT,
                    VehicleRight.TOGGLE_CHARGE,
                    VehicleRight.CHARGE_LIMIT,
                    VehicleRight.HEALTHY_CHARGING,
                    VehicleRight.WINDSHIELD_DEFROST,
                    VehicleRight.STEERING_WHEEL_HEAT,
                ],
                abilities=[
                    VehicleAbility.BASE,
                    VehicleAbility.STATUS_DATA,
                    VehicleAbility.GPS,
                    VehicleAbility.AC_ON,
                    VehicleAbility.BATTERY_DETAIL,
                    VehicleAbility.LOCK_UNLOCK,
                    VehicleAbility.FIND_CAR,
                    VehicleAbility.CAR_TPMS,
                    VehicleAbility.MILEAGE_ENERGY,
                    VehicleAbility.CHARGE_LIMIT,
                ],
            )
        ]
        now = datetime.now(UTC).replace(tzinfo=None)
        self._status = VehicleStatus(
            battery=BatteryStatus(
                soc=78,
                precise_soc=78.4,
                charge_state=ChargeState.CHARGING,
                charge_remain_time=45,
                charge_plan=ChargePlan(
                    soc_setting=80,
                    enabled=1,
                    start="23:00",
                    end="06:00",
                    cycles="1,2,3,4,5",
                ),
                ac_input_slow_charge=1,
                dc_input_fast_charge=0,
                dump_energy=44100,
                battery_current=-26.5,
                battery_voltage=415.0,
                expected_mileage=342,
                min_battery_temp=21,
                healthy_charge_enabled=1,
            ),
            driving=DrivingStatus(
                speed=0,
                total_mileage=4825,
                gear_status=GearStatus.PARK,
                vehicle_state=0,
                live_remaining_range=338,
                max_range=434,
                parking_brake_state=1,
            ),
            location=LocationStatus(
                latitude=52.3676,
                longitude=4.9041,
                latitude_signed=True,
                longitude_signed=True,
            ),
            climate=ClimateStatus(
                ac_switch=False,
                ac_setting=21.0,
                ac_setting_right=21.0,
                interior_temp=19.5,
                outdoor_temp=11,
                ac_air_volume=0,
                ac_cooling_and_heating=HvacDirection.WIND,
                recirculation_mode=RecirculationMode.FRESH_AIR,
                windshield_defrost=WindshieldDefrostState.OFF,
                rear_window_heating=0,
                climate_mode=HvacMode.OFF,
                ac_operate_mode=AcOperateMode.AUTO,
            ),
            doors=DoorStatus(
                driver_door_lock_status=True,
                lbcm_driver_door_status=False,
                rbcm_driver_door_status=False,
                lbcm_left_rear_door_status=False,
                rbcm_right_rear_door_status=False,
                bbcm_back_door_status=False,
            ),
            windows=WindowStatus(
                left_front_window_percent=0,
                right_front_window_percent=0,
                left_rear_window_percent=0,
                right_rear_window_percent=0,
                driver_window_status=False,
                right_front_window_status=False,
                left_rear_window_status=False,
                right_rear_window_status=False,
                sun_shade=0,
            ),
            tires=TirePressure(
                front_left_kpa=250,
                front_right_kpa=251,
                rear_left_kpa=252,
                rear_right_kpa=250,
                front_left_state=0,
                front_right_state=0,
                rear_left_state=0,
                rear_right_state=0,
            ),
            connectivity=ConnectivityStatus(
                bluetooth_state=False,
                hotspot_state=False,
            ),
            seat_comfort=SeatComfortStatus(
                driver_seat_heating=0,
                driver_seat_ventilation=0,
                passenger_seat_heating=0,
                passenger_seat_ventilation=0,
                steering_wheel_heating=0,
            ),
            security=SecurityStatus(
                vehicle_security_active=VehicleSecurityState.ACTIVE_1,
                sentry_mode=0,
                left_mirror_heating=0,
                right_mirror_heating=0,
                roof_opening=0,
            ),
            ignition=IgnitionStatus(
                bcm_key_position_on1=False,
                bcm_key_position_on2=False,
                bcm_key_position_on3=False,
            ),
            collect_time=now,
            create_time=now,
        )

    async def login(self) -> None:
        self._logged_in = True

    async def close(self) -> None:
        self._logged_in = False

    async def get_vehicle_list(self) -> list[Vehicle]:
        return list(self._vehicles)

    async def get_vehicle_status(self, vehicle: Vehicle) -> VehicleStatus:
        self._status.collect_time = datetime.now(UTC).replace(tzinfo=None)
        return self._status

    async def get_charge_schedule(self, vin: str) -> dict[str, Any]:
        plan = self._status.battery.charge_plan
        return {
            "chargeEnable": plan.enabled,
            "chargesoc": plan.soc_setting,
            "starttime": plan.start,
            "endtime": plan.end,
            "cycles": plan.cycles,
        }

    async def get_charging_daily_detail(
        self,
        vin: str,
        *,
        start_time: date,
        end_time: date,
        timezone: str = "GMT+00:00",
        page_num: int = 1,
        page_size: int = 10,
    ) -> ChargeDailyDetailPage:
        if page_num > 1:
            return ChargeDailyDetailPage(records=[])
        now = datetime.now(UTC)
        sessions = [
            ChargeRecord(
                start_ts=int((now - timedelta(days=1, hours=4)).timestamp() * 1000),
                end_ts=int((now - timedelta(days=1, hours=1)).timestamp() * 1000),
                charge_type=ChargeType.AC,
                energy_kwh=28.4,
                longitude="4.9041",
                latitude="52.3676",
                timezone=timezone,
            ),
            ChargeRecord(
                start_ts=int((now - timedelta(days=4, hours=2)).timestamp() * 1000),
                end_ts=int((now - timedelta(days=4, hours=1, minutes=32)).timestamp() * 1000),
                charge_type=ChargeType.DC,
                energy_kwh=36.2,
                longitude="5.1214",
                latitude="52.0907",
                timezone=timezone,
            ),
            ChargeRecord(
                start_ts=int((now - timedelta(days=8, hours=5)).timestamp() * 1000),
                end_ts=int((now - timedelta(days=8, hours=2, minutes=15)).timestamp() * 1000),
                charge_type=ChargeType.AC,
                energy_kwh=24.8,
                longitude="4.9041",
                latitude="52.3676",
                timezone=timezone,
            ),
        ]
        filtered = [
            record
            for record in sessions
            if record.start_datetime is not None
            and start_time <= record.start_datetime.date() <= end_time
        ]
        return ChargeDailyDetailPage(records=filtered[:page_size])

    async def get_mileage_energy_history(
        self, vehicle: Vehicle, *, start: datetime, end: datetime
    ) -> MileageEnergyHistory:
        total_days = max(1, min((end.date() - start.date()).days + 1, 31))
        daily_patterns = [
            (42.5, 6.8),
            (18.0, 2.9),
            (65.2, 10.7),
            (0.0, 0.0),
            (31.4, 5.1),
            (54.0, 8.9),
            (27.8, 4.4),
        ]
        days: list[DailyMileageEnergy] = []
        odometer = 4825.0
        window_km = 0.0
        for idx in range(total_days):
            day_date = start.date() + timedelta(days=idx)
            km, kwh = daily_patterns[idx % len(daily_patterns)]
            window_km += km
            days.append(
                DailyMileageEnergy(
                    day=day_date.isoformat(),
                    day_ms=int(
                        datetime.combine(day_date, datetime.min.time(), tzinfo=UTC).timestamp()
                        * 1000
                    ),
                    odometer_km=round(odometer - (total_days - 1 - idx) * 30.0, 1),
                    mileage_km=km,
                    mileage_mi=round(km * 0.621371, 2),
                    energy_kwh=kwh,
                )
            )
        return MileageEnergyHistory(
            total_mileage_km=4825.0,
            total_mileage_mi=2998.1,
            delivery_days=124,
            total_energy_kwh=792.4,
            window_mileage_km=round(window_km, 2),
            window_mileage_mi=round(window_km * 0.621371, 2),
            days=days,
        )

    async def get_consumption_breakdown(
        self, vehicle: Vehicle, *, start: datetime, end: datetime
    ) -> ConsumptionBreakdown:
        total_days = max(1, (end.date() - start.date()).days + 1)
        scale = total_days / 7.0
        return ConsumptionBreakdown(
            driver_ec=round(31.6 * scale, 2),
            ac_ec=round(4.9 * scale, 2),
            other_ec=round(2.3 * scale, 2),
        )

    async def get_consumption_weekly_rank(self, vehicle: Vehicle) -> ConsumptionWeeklyRank:
        today = date.today()
        weekly = [
            WeeklyConsumption(
                week_start=(today - timedelta(weeks=i + 1)).isoformat(),
                week_end=(today - timedelta(weeks=i)).isoformat(),
                hundred_km_ec=round(15.6 + i * 0.3, 2),
                hundred_mi_kwh_ec=round((15.6 + i * 0.3) * 1.60934, 2),
            )
            for i in range(4)
        ]
        return ConsumptionWeeklyRank(
            rank=ConsumptionRank(
                result=1,
                rank="84%",
                hundred_km_ec=15.9,
                hundred_mi_kwh_ec=25.6,
            ),
            weekly=weekly,
        )

    async def get_software_info(self, vehicle: Vehicle) -> SoftwareInfo:
        return SoftwareInfo(
            current_version=SoftwareVersion(
                version="1.05.18",
                install_time=int((datetime.now(UTC) - timedelta(days=19)).timestamp() * 1000),
                request_version_id=None,
                state=None,
                release_notes={
                    "en-GB": [
                        SoftwareReleaseNote(
                            title="Charging & Efficiency",
                            content=(
                                "Improved cold-weather battery preconditioning and "
                                "AC schedule stability."
                            ),
                        )
                    ]
                },
                packages=[],
            ),
            new_version=None,
        )

    async def lock_vehicle(self, vin: str) -> dict[str, Any]:
        self._status.doors.driver_door_lock_status = True
        return {"code": 0, "msg": "mock: vehicle locked"}

    async def unlock_vehicle(self, vin: str) -> dict[str, Any]:
        self._status.doors.driver_door_lock_status = False
        return {"code": 0, "msg": "mock: vehicle unlocked"}

    async def find_vehicle(self, vin: str) -> dict[str, Any]:
        return {"code": 0, "msg": "mock: horn and lights triggered"}

    async def ac_on(self, vin: str, *, params: dict[str, str] | None = None) -> dict[str, Any]:
        self._status.climate.ac_switch = True
        if params and "temperature" in params:
            self._status.climate.ac_setting = float(params["temperature"])
        return {"code": 0, "msg": "mock: AC turned on", "params": params or {}}

    async def ac_off(self, vin: str) -> dict[str, Any]:
        self._status.climate.ac_switch = False
        return {"code": 0, "msg": "mock: AC turned off"}

    async def quick_cool(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        self._status.climate.ac_switch = True
        self._status.climate.climate_mode = HvacMode.FAST_COOL
        return {"code": 0, "msg": "mock: quick cool started"}

    async def quick_heat(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        self._status.climate.ac_switch = True
        self._status.climate.climate_mode = HvacMode.FAST_HEAT
        return {"code": 0, "msg": "mock: quick heat started"}

    async def windshield_defrost(
        self, vin: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        self._status.climate.windshield_defrost = WindshieldDefrostState.ON_1
        return {"code": 0, "msg": "mock: windshield defrost activated"}

    async def steering_wheel_heat_on(self, vin: str) -> dict[str, Any]:
        self._status.seat_comfort.steering_wheel_heating = 1
        return {"code": 0, "msg": "mock: steering wheel heating enabled"}

    async def steering_wheel_heat_off(self, vin: str) -> dict[str, Any]:
        self._status.seat_comfort.steering_wheel_heating = 0
        return {"code": 0, "msg": "mock: steering wheel heating disabled"}

    async def start_charging(self, vin: str) -> dict[str, Any]:
        self._status.battery.charge_state = ChargeState.CHARGING
        return {"code": 0, "msg": "mock: charging started"}

    async def stop_charging(self, vin: str) -> dict[str, Any]:
        self._status.battery.charge_state = ChargeState.PAUSE
        return {"code": 0, "msg": "mock: charging stopped"}

    async def battery_preheat(self, vin: str) -> dict[str, Any]:
        self._status.battery.battery_thermal_request = 1
        return {"code": 0, "msg": "mock: battery preheating enabled"}

    async def battery_preheat_off(self, vin: str) -> dict[str, Any]:
        self._status.battery.battery_thermal_request = 0
        return {"code": 0, "msg": "mock: battery preheating disabled"}

    async def healthy_charging_on(self, vin: str) -> dict[str, Any]:
        self._status.battery.healthy_charge_enabled = 1
        return {"code": 0, "msg": "mock: healthy charging enabled"}

    async def healthy_charging_off(self, vin: str) -> dict[str, Any]:
        self._status.battery.healthy_charge_enabled = 0
        return {"code": 0, "msg": "mock: healthy charging disabled"}

    async def set_charge_limit(self, vin: str, charge_limit_percent: int) -> dict[str, Any]:
        self._status.battery.charge_plan.soc_setting = charge_limit_percent
        return {"code": 0, "msg": f"mock: charge limit set to {charge_limit_percent}%"}


def build_backend(settings: Settings) -> LeapmotorBackend:
    """Create either the mock backend or a live `AsyncLeapmotorApiClient`."""
    if settings.leapmotor_mock_mode:
        logger.info("Starting mcp-leapy in MOCK mode (LEAPMOTOR_MOCK_MODE=true)")
        return MockLeapmotorClient()

    settings.validate_live_credentials()
    assert settings.leapmotor_app_cert_path is not None
    assert settings.leapmotor_app_key_path is not None

    kwargs: dict[str, Any] = {
        "username": settings.leapmotor_username,
        "password": settings.leapmotor_password.get_secret_value(),
        "app_cert_path": settings.leapmotor_app_cert_path,
        "app_key_path": settings.leapmotor_app_key_path,
        "language": settings.leapmotor_language,
        "hemisphere_guard": HemisphereGuard(),
    }
    if settings.leapmotor_base_url:
        kwargs["base_url"] = settings.leapmotor_base_url
    if settings.control_enabled and settings.leapmotor_operation_password is not None:
        kwargs["operation_password"] = settings.leapmotor_operation_password.get_secret_value()

    sync_client = LeapmotorApiClient(**kwargs)
    return AsyncLeapmotorApiClient(sync_client)


class LeapmotorService:
    """High-level service managing Leapmotor auth, VIN resolution, and short TTL caching."""

    def __init__(self, settings: Settings, backend: LeapmotorBackend | None = None) -> None:
        self.settings = settings
        self._backend: LeapmotorBackend | None = backend
        self._logged_in = False
        self._auth_lock = asyncio.Lock()
        self._vehicles_cache: _CacheEntry[list[Vehicle]] | None = None
        self._status_cache: dict[str, _CacheEntry[VehicleStatus]] = {}

    def _get_or_create_backend(self) -> LeapmotorBackend:
        if self._backend is None:
            self._backend = build_backend(self.settings)
        return self._backend

    async def ensure_authenticated(self) -> LeapmotorBackend:
        """Lazily initialize and authenticate the Leapmotor API client."""
        backend = self._get_or_create_backend()
        if self._logged_in:
            return backend

        async with self._auth_lock:
            if self._logged_in:
                return backend
            try:
                await backend.login()
            except LeapmotorMissingAppCertError as exc:
                raise LeapmotorServiceError(
                    "Leapmotor mTLS certificate files are missing or invalid. "
                    "Verify LEAPMOTOR_APP_CERT_PATH and LEAPMOTOR_APP_KEY_PATH "
                    "(obtained from https://github.com/markoceri/leapmotor-certs)."
                ) from exc
            except LeapmotorAuthError as exc:
                raise LeapmotorServiceError(
                    f"Leapmotor authentication failed: {exc}. "
                    "Check LEAPMOTOR_USERNAME, LEAPMOTOR_PASSWORD, and your certificates."
                ) from exc
            except LeapmotorApiError as exc:
                raise LeapmotorServiceError(f"Leapmotor API login error: {exc}") from exc
            self._logged_in = True
            return backend

    async def close(self) -> None:
        """Close the underlying backend cleanly."""
        if self._backend is not None:
            await self._backend.close()
        self._logged_in = False
        self._vehicles_cache = None
        self._status_cache.clear()

    def invalidate_status(self, vin: str) -> None:
        """Evict cached live status for a VIN (e.g. after sending a remote command)."""
        self._status_cache.pop(vin.upper(), None)

    async def list_vehicles(self, *, force_refresh: bool = False) -> list[Vehicle]:
        """Return all vehicles linked to the Leapmotor account."""
        ttl = self.settings.leapmotor_cache_ttl_seconds
        now = time.monotonic()
        if (
            not force_refresh
            and ttl > 0
            and self._vehicles_cache is not None
            and now < self._vehicles_cache.expires_at
        ):
            return list(self._vehicles_cache.value)

        backend = await self.ensure_authenticated()
        try:
            vehicles = await backend.get_vehicle_list()
        except LeapmotorApiError as exc:
            raise LeapmotorServiceError(f"Failed to list Leapmotor vehicles: {exc}") from exc

        if ttl > 0:
            vehicle_ttl = max(ttl * 5, 60)
            self._vehicles_cache = _CacheEntry(value=list(vehicles), expires_at=now + vehicle_ttl)
        return list(vehicles)

    async def resolve_vehicle(self, vin: str | None = None) -> Vehicle:
        """Resolve a target vehicle by explicit VIN, default VIN, or sole vehicle on account."""
        vehicles = await self.list_vehicles()
        if not vehicles:
            raise LeapmotorServiceError(
                "No Leapmotor vehicles were found on this account."
            )

        target_vin = (vin or self.settings.leapmotor_default_vin or "").strip().upper()
        if target_vin:
            for vehicle in vehicles:
                if vehicle.vin.upper() == target_vin:
                    return vehicle
            available = ", ".join(f"{v.vin} ({v.car_type})" for v in vehicles)
            raise LeapmotorServiceError(
                f"Vehicle with VIN '{target_vin}' not found. Available vehicles: {available}"
            )

        if len(vehicles) == 1:
            return vehicles[0]

        available = ", ".join(f"{v.vin} ({v.car_type})" for v in vehicles)
        raise LeapmotorServiceError(
            "Multiple vehicles found on this account; please specify a `vin` parameter or set "
            f"LEAPMOTOR_DEFAULT_VIN. Available vehicles: {available}"
        )

    async def get_vehicle_status(
        self, vin: str | None = None, *, force_refresh: bool = False
    ) -> tuple[Vehicle, VehicleStatus, bool]:
        """Return `(vehicle, status, from_cache)` with short TTL caching."""
        vehicle = await self.resolve_vehicle(vin)
        cache_key = vehicle.vin.upper()
        ttl = self.settings.leapmotor_cache_ttl_seconds
        now = time.monotonic()

        if not force_refresh and ttl > 0:
            cached = self._status_cache.get(cache_key)
            if cached is not None and now < cached.expires_at:
                return vehicle, cached.value, True

        backend = await self.ensure_authenticated()
        try:
            status = await backend.get_vehicle_status(vehicle)
        except LeapmotorApiError as exc:
            raise LeapmotorServiceError(
                f"Failed to fetch vehicle status for {vehicle.vin}: {exc}"
            ) from exc

        if ttl > 0:
            self._status_cache[cache_key] = _CacheEntry(value=status, expires_at=now + ttl)
        return vehicle, status, False

    async def get_charge_schedule(self, vehicle: Vehicle) -> dict[str, Any] | None:
        """Fetch charge schedule; returns None gracefully if unsupported on the vehicle model."""
        backend = await self.ensure_authenticated()
        try:
            return await backend.get_charge_schedule(vehicle.vin)
        except (LeapmotorPermissionError, LeapmotorApiError) as exc:
            logger.debug("Charge schedule unavailable for %s: %s", vehicle.vin, exc)
            return None

    async def get_charging_history(
        self,
        vin: str | None = None,
        *,
        start_date: date,
        end_date: date,
        timezone: str | None = None,
        max_pages: int = 10,
        page_size: int = 20,
    ) -> tuple[Vehicle, list[ChargeRecord]]:
        """Fetch paginated charging sessions across the requested date window."""
        vehicle = await self.resolve_vehicle(vin)
        backend = await self.ensure_authenticated()
        tz = timezone or self.settings.leapmotor_timezone
        records: list[ChargeRecord] = []

        try:
            for page_num in range(1, max_pages + 1):
                page = await backend.get_charging_daily_detail(
                    vehicle.vin,
                    start_time=start_date,
                    end_time=end_date,
                    timezone=tz,
                    page_num=page_num,
                    page_size=page_size,
                )
                if not page.records:
                    break
                records.extend(page.records)
                if len(page.records) < page_size:
                    break
        except LeapmotorApiError as exc:
            raise LeapmotorServiceError(
                f"Failed to fetch charging history for {vehicle.vin}: {exc}"
            ) from exc

        return vehicle, records

    async def get_efficiency_data(
        self,
        vin: str | None = None,
        *,
        start: datetime,
        end: datetime,
    ) -> tuple[
        Vehicle,
        MileageEnergyHistory | None,
        ConsumptionBreakdown | None,
        ConsumptionWeeklyRank | None,
        list[str],
    ]:
        """Fetch mileage/energy history, category breakdown, and weekly efficiency trends."""
        vehicle = await self.resolve_vehicle(vin)
        backend = await self.ensure_authenticated()
        warnings: list[str] = []

        history: MileageEnergyHistory | None = None
        breakdown: ConsumptionBreakdown | None = None
        weekly_rank: ConsumptionWeeklyRank | None = None

        try:
            history = await backend.get_mileage_energy_history(vehicle, start=start, end=end)
        except LeapmotorApiError as exc:
            warnings.append(f"Mileage/energy history unavailable: {exc}")

        try:
            breakdown = await backend.get_consumption_breakdown(vehicle, start=start, end=end)
        except LeapmotorApiError as exc:
            warnings.append(f"Consumption breakdown unavailable: {exc}")

        try:
            weekly_rank = await backend.get_consumption_weekly_rank(vehicle)
        except LeapmotorApiError as exc:
            warnings.append(f"Weekly consumption rank unavailable: {exc}")

        if history is None and breakdown is None and weekly_rank is None:
            raise LeapmotorServiceError(
                f"Unable to retrieve efficiency telemetry for {vehicle.vin}: "
                + "; ".join(warnings)
            )

        return vehicle, history, breakdown, weekly_rank, warnings

    async def get_software_info(self, vin: str | None = None) -> tuple[Vehicle, SoftwareInfo]:
        """Fetch installed firmware version and any pending OTA update."""
        vehicle = await self.resolve_vehicle(vin)
        backend = await self.ensure_authenticated()
        try:
            info = await backend.get_software_info(vehicle)
        except LeapmotorPermissionError as exc:
            raise LeapmotorServiceError(
                f"Software/OTA info for {vehicle.vin} is only available to the vehicle owner "
                "(shared accounts do not have permission)."
            ) from exc
        except LeapmotorApiError as exc:
            raise LeapmotorServiceError(
                f"Failed to fetch software info for {vehicle.vin}: {exc}"
            ) from exc
        return vehicle, info

    async def execute_control(
        self,
        vin: str | None,
        action_name: str,
        method_name: str,
        /,
        **kwargs: Any,
    ) -> tuple[Vehicle, dict[str, Any]]:
        """Execute an opt-in remote control command and invalidate cached status."""
        if not self.settings.control_enabled:
            raise LeapmotorServiceError(
                "Remote vehicle controls are disabled. Set LEAPMOTOR_ENABLE_CONTROL=true "
                "and LEAPMOTOR_OPERATION_PASSWORD to enable control commands."
            )

        vehicle = await self.resolve_vehicle(vin)
        backend = await self.ensure_authenticated()
        method = getattr(backend, method_name)
        try:
            response = await method(vehicle.vin, **kwargs)
        except LeapmotorPermissionError as exc:
            raise LeapmotorServiceError(
                f"Vehicle {vehicle.vin} ({vehicle.car_type}) or this account does not have "
                f"permission for '{action_name}': {exc}"
            ) from exc
        except LeapmotorApiError as exc:
            raise LeapmotorServiceError(
                f"Remote command '{action_name}' failed for {vehicle.vin}: {exc}"
            ) from exc

        self.invalidate_status(vehicle.vin)
        return vehicle, response
