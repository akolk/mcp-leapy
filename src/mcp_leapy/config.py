"""Configuration management for mcp-leapy."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Leapmotor cloud authentication
    leapmotor_username: str = ""
    leapmotor_password: SecretStr = SecretStr("")
    leapmotor_app_cert_path: Path | None = None
    leapmotor_app_key_path: Path | None = None

    # Optional Leapmotor API overrides
    leapmotor_base_url: str | None = None
    leapmotor_language: str = "en-GB"
    leapmotor_default_vin: str | None = None
    leapmotor_timezone: str = "GMT+00:00"

    # Caching & privacy
    leapmotor_cache_ttl_seconds: int = Field(default=30, ge=0, le=3600)
    leapmotor_reverse_geocode: bool = False

    # Opt-in remote vehicle control (both flag and vehicle PIN must be set)
    leapmotor_enable_control: bool = False
    leapmotor_operation_password: SecretStr | None = None

    # Local testing / simulation mode
    leapmotor_mock_mode: bool = False

    # MCP transport settings
    mcp_transport: Literal["stdio", "streamable-http"] = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = Field(default=8000, ge=1, le=65535)
    mcp_http_auth_token: SecretStr | None = None

    @property
    def control_enabled(self) -> bool:
        """True only when remote controls are opted in AND a vehicle PIN is configured."""
        return bool(
            self.leapmotor_enable_control
            and self.leapmotor_operation_password is not None
            and self.leapmotor_operation_password.get_secret_value().strip()
        )

    @property
    def http_auth_token_value(self) -> str | None:
        """Return the configured HTTP Bearer token, or None if unset."""
        if self.mcp_http_auth_token is None:
            return None
        value = self.mcp_http_auth_token.get_secret_value().strip()
        return value or None

    def validate_live_credentials(self) -> None:
        """Validate that live Leapmotor credentials and mTLS certificate files are present."""
        if self.leapmotor_mock_mode:
            return

        missing: list[str] = []
        if not self.leapmotor_username.strip():
            missing.append("LEAPMOTOR_USERNAME")
        if not self.leapmotor_password.get_secret_value().strip():
            missing.append("LEAPMOTOR_PASSWORD")
        if self.leapmotor_app_cert_path is None:
            missing.append("LEAPMOTOR_APP_CERT_PATH")
        if self.leapmotor_app_key_path is None:
            missing.append("LEAPMOTOR_APP_KEY_PATH")

        if missing:
            raise ValueError(
                "Missing required Leapmotor configuration: "
                + ", ".join(missing)
                + ". Set them in your environment/.env "
                "(or enable LEAPMOTOR_MOCK_MODE=true for testing)."
            )

        assert self.leapmotor_app_cert_path is not None
        assert self.leapmotor_app_key_path is not None

        if not self.leapmotor_app_cert_path.is_file():
            raise ValueError(
                f"LEAPMOTOR_APP_CERT_PATH does not exist: {self.leapmotor_app_cert_path}. "
                "Download app_cert.pem from https://github.com/markoceri/leapmotor-certs."
            )
        if not self.leapmotor_app_key_path.is_file():
            raise ValueError(
                f"LEAPMOTOR_APP_KEY_PATH does not exist: {self.leapmotor_app_key_path}. "
                "Download app_key.pem from https://github.com/markoceri/leapmotor-certs."
            )
