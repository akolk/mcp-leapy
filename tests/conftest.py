"""Shared pytest fixtures for mcp-leapy tests."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from leapmotor_api import (
    BatteryStatus,
    ChargeDailyDetailPage,
    ChargePlan,
    ChargeRecord,
    ChargeState,
    ChargeType,
    ClimateStatus,
    ConsumptionBreakdown,
    ConsumptionRank,
    ConsumptionWeeklyRank,
    DailyMileageEnergy,
    DoorStatus,
    DrivingStatus,
    GearStatus,
    IgnitionStatus,
    LocationStatus,
    MileageEnergyHistory,
    SeatComfortStatus,
    SecurityStatus,
    SoftwareInfo,
    SoftwareVersion,
    TirePressure,
    Vehicle,
    VehicleStatus,
    WeeklyConsumption,
    WindowStatus,
)
from pydantic import SecretStr

from mcp_leapy.client import LeapmotorService, MockLeapmotorClient
from mcp_leapy.config import Settings


class CountingMockBackend(MockLeapmotorClient):
    """Mock backend that counts API invocations for cache/control verification."""

    def __init__(self, *, vehicles: list[Vehicle] | None = None) -> None:
        super().__init__()
        if vehicles is not None:
            self._vehicles = vehicles
        self.login_calls = 0
        self.list_calls = 0
        self.status_calls = 0
        self.control_calls: list[tuple[str, str, dict[str, Any]]] = []

    async def login(self) -> None:
        self.login_calls += 1
        await super().login()

    async def get_vehicle_list(self) -> list[Vehicle]:
        self.list_calls += 1
        return await super().get_vehicle_list()

    async def get_vehicle_status(self, vehicle: Vehicle) -> VehicleStatus:
        self.status_calls += 1
        return await super().get_vehicle_status(vehicle)

    async def lock_vehicle(self, vin: str) -> dict[str, Any]:
        self.control_calls.append(("lock_vehicle", vin, {}))
        return await super().lock_vehicle(vin)

    async def unlock_vehicle(self, vin: str) -> dict[str, Any]:
        self.control_calls.append(("unlock_vehicle", vin, {}))
        return await super().unlock_vehicle(vin)

    async def ac_on(self, vin: str, *, params: dict[str, str] | None = None) -> dict[str, Any]:
        self.control_calls.append(("ac_on", vin, {"params": params}))
        return await super().ac_on(vin, params=params)

    async def set_charge_limit(self, vin: str, charge_limit_percent: int) -> dict[str, Any]:
        self.control_calls.append(
            ("set_charge_limit", vin, {"charge_limit_percent": charge_limit_percent})
        )
        return await super().set_charge_limit(vin, charge_limit_percent)

    async def find_vehicle(self, vin: str) -> dict[str, Any]:
        self.control_calls.append(("find_vehicle", vin, {}))
        return await super().find_vehicle(vin)


@pytest.fixture
def mock_settings() -> Settings:
    return Settings(
        leapmotor_mock_mode=True,
        leapmotor_cache_ttl_seconds=30,
        leapmotor_enable_control=False,
        leapmotor_reverse_geocode=False,
    )


@pytest.fixture
def control_settings() -> Settings:
    return Settings(
        leapmotor_mock_mode=True,
        leapmotor_cache_ttl_seconds=30,
        leapmotor_enable_control=True,
        leapmotor_operation_password=SecretStr("123456"),
        leapmotor_reverse_geocode=False,
    )


@pytest.fixture
def counting_backend() -> CountingMockBackend:
    return CountingMockBackend()


@pytest.fixture
def mock_service(
    mock_settings: Settings, counting_backend: CountingMockBackend
) -> LeapmotorService:
    return LeapmotorService(mock_settings, backend=counting_backend)


@pytest.fixture
def sample_b05_vehicle() -> Vehicle:
    return Vehicle(
        vin="LFZ1B05TEST000002",
        car_type="B05",
        email="driver@example.com",
        plate_number="B05-EV",
        car_id="car-b05",
        user_nickname="Driver",
        vehicle_nickname="City B05",
        year=2026,
    )


@pytest.fixture
def sample_minimal_status() -> VehicleStatus:
    """Sparse status simulating a model or poll with several unavailable sensors."""
    return VehicleStatus(
        battery=BatteryStatus(soc=55, charge_state=ChargeState.NOT_CHARGING, expected_mileage=210),
        driving=DrivingStatus(speed=0, total_mileage=1200, gear_status=GearStatus.PARK),
        location=LocationStatus(latitude=None, longitude=None),
        climate=ClimateStatus(ac_switch=False, outdoor_temp=14),
        doors=DoorStatus(driver_door_lock_status=True),
        windows=WindowStatus(),
        tires=TirePressure(),
        seat_comfort=SeatComfortStatus(),
        security=SecurityStatus(),
        ignition=IgnitionStatus(),
        collect_time=datetime(2026, 11, 29, 12, 0, 0),
    )


def make_charge_page() -> ChargeDailyDetailPage:
    t0 = int(datetime(2026, 11, 20, 22, 0, tzinfo=UTC).timestamp() * 1000)
    t1 = int(datetime(2026, 11, 21, 2, 0, tzinfo=UTC).timestamp() * 1000)
    t2 = int(datetime(2026, 11, 25, 14, 0, tzinfo=UTC).timestamp() * 1000)
    t3 = int(datetime(2026, 11, 25, 14, 30, tzinfo=UTC).timestamp() * 1000)
    return ChargeDailyDetailPage(
        records=[
            ChargeRecord(
                start_ts=t0,
                end_ts=t1,
                charge_type=ChargeType.AC,
                energy_kwh=22.0,
                longitude="4.9",
                latitude="52.3",
                timezone="GMT+01:00",
            ),
            ChargeRecord(
                start_ts=t2,
                end_ts=t3,
                charge_type=ChargeType.DC,
                energy_kwh=40.0,
                longitude="5.1",
                latitude="52.0",
                timezone="GMT+01:00",
            ),
        ]
    )


def make_efficiency_inputs() -> tuple[
    MileageEnergyHistory, ConsumptionBreakdown, ConsumptionWeeklyRank
]:
    history = MileageEnergyHistory(
        total_mileage_km=2000.0,
        total_mileage_mi=1242.7,
        delivery_days=60,
        total_energy_kwh=340.0,
        window_mileage_km=200.0,
        window_mileage_mi=124.3,
        days=[
            DailyMileageEnergy(
                day=date(2026, 11, 27).isoformat(),
                day_ms=None,
                odometer_km=1900.0,
                mileage_km=100.0,
                mileage_mi=62.1,
                energy_kwh=16.0,
            ),
            DailyMileageEnergy(
                day=date(2026, 11, 28).isoformat(),
                day_ms=None,
                odometer_km=1900.0,
                mileage_km=0.0,
                mileage_mi=0.0,
                energy_kwh=0.0,
            ),
            DailyMileageEnergy(
                day=date(2026, 11, 29).isoformat(),
                day_ms=None,
                odometer_km=2000.0,
                mileage_km=100.0,
                mileage_mi=62.1,
                energy_kwh=18.0,
            ),
        ],
    )
    breakdown = ConsumptionBreakdown(driver_ec=26.0, ac_ec=5.0, other_ec=3.0)
    weekly_rank = ConsumptionWeeklyRank(
        rank=ConsumptionRank(result=1, rank="80%", hundred_km_ec=17.0, hundred_mi_kwh_ec=27.3),
        weekly=[
            WeeklyConsumption(
                week_start="2026-11-23",
                week_end="2026-11-29",
                hundred_km_ec=17.0,
                hundred_mi_kwh_ec=27.3,
            )
        ],
    )
    return history, breakdown, weekly_rank


def make_software_info() -> SoftwareInfo:
    return SoftwareInfo(
        current_version=SoftwareVersion(
            version="1.05.18",
            install_time=None,
            request_version_id=None,
            state=None,
            release_notes={},
            packages=[],
        ),
        new_version=None,
    )


def make_charge_plan() -> ChargePlan:
    return ChargePlan(soc_setting=80, enabled=1, start="23:00", end="06:00", cycles="1,2,3")
