"""Tests for LeapmotorService caching, VIN resolution, and configuration validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from leapmotor_api import LeapmotorAuthError, Vehicle
from pydantic import SecretStr

from mcp_leapy.client import LeapmotorService, LeapmotorServiceError
from mcp_leapy.config import Settings

from .conftest import CountingMockBackend


async def test_status_cache_hit_and_force_refresh(
    mock_service: LeapmotorService,
    counting_backend: CountingMockBackend,
) -> None:
    _, _, from_cache_1 = await mock_service.get_vehicle_status()
    _, _, from_cache_2 = await mock_service.get_vehicle_status()
    _, _, from_cache_3 = await mock_service.get_vehicle_status(force_refresh=True)

    assert from_cache_1 is False
    assert from_cache_2 is True
    assert from_cache_3 is False
    assert counting_backend.login_calls == 1
    assert counting_backend.status_calls == 2


async def test_vehicle_resolution_single_and_multiple(sample_b05_vehicle: Vehicle) -> None:
    v1 = Vehicle(
        vin="LFZ1B10TEST000001",
        car_type="B10",
        email=None,
        plate_number=None,
        car_id="1",
        user_nickname=None,
        vehicle_nickname="B10",
    )
    backend = CountingMockBackend(vehicles=[v1, sample_b05_vehicle])
    settings = Settings(leapmotor_mock_mode=True)
    service = LeapmotorService(settings, backend=backend)

    # Ambiguous when multiple vehicles exist and no VIN/default is set
    with pytest.raises(LeapmotorServiceError, match="Multiple vehicles found"):
        await service.resolve_vehicle()

    # Explicit VIN works case-insensitively
    resolved = await service.resolve_vehicle("lfz1b05test000002")
    assert resolved.vin == sample_b05_vehicle.vin

    # Unknown VIN raises informative error listing available VINs
    with pytest.raises(LeapmotorServiceError, match="LFZ1B10TEST000001"):
        await service.resolve_vehicle("NONEXISTENTVIN")

    # Default VIN resolves cleanly when vin is omitted
    default_service = LeapmotorService(
        Settings(leapmotor_mock_mode=True, leapmotor_default_vin=v1.vin),
        backend=backend,
    )
    assert (await default_service.resolve_vehicle()).vin == v1.vin


async def test_auth_error_is_translated() -> None:
    class FailingBackend(CountingMockBackend):
        async def login(self) -> None:
            raise LeapmotorAuthError("invalid password")

    service = LeapmotorService(Settings(leapmotor_mock_mode=True), backend=FailingBackend())
    with pytest.raises(LeapmotorServiceError, match="authentication failed"):
        await service.list_vehicles()


def test_settings_control_requires_flag_and_pin() -> None:
    assert Settings(leapmotor_enable_control=False).control_enabled is False
    assert Settings(leapmotor_enable_control=True).control_enabled is False
    assert (
        Settings(
            leapmotor_enable_control=True,
            leapmotor_operation_password=SecretStr("   "),
        ).control_enabled
        is False
    )
    assert (
        Settings(
            leapmotor_enable_control=True,
            leapmotor_operation_password=SecretStr("123456"),
        ).control_enabled
        is True
    )


def test_validate_live_credentials_checks_missing_and_files(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="LEAPMOTOR_USERNAME"):
        Settings(leapmotor_mock_mode=False).validate_live_credentials()

    missing_cert = tmp_path / "missing_cert.pem"
    key_file = tmp_path / "app_key.pem"
    key_file.write_text("dummy", encoding="utf-8")

    with pytest.raises(ValueError, match="LEAPMOTOR_APP_CERT_PATH does not exist"):
        Settings(
            leapmotor_mock_mode=False,
            leapmotor_username="user@example.com",
            leapmotor_password=SecretStr("secret"),
            leapmotor_app_cert_path=missing_cert,
            leapmotor_app_key_path=key_file,
        ).validate_live_credentials()

    cert_file = tmp_path / "app_cert.pem"
    cert_file.write_text("dummy", encoding="utf-8")
    Settings(
        leapmotor_mock_mode=False,
        leapmotor_username="user@example.com",
        leapmotor_password=SecretStr("secret"),
        leapmotor_app_cert_path=cert_file,
        leapmotor_app_key_path=key_file,
    ).validate_live_credentials()
