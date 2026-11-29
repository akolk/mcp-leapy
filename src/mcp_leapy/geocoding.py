"""Optional OpenStreetMap Nominatim reverse geocoding with coordinate caching."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
_USER_AGENT = "mcp-leapy/0.1.0 (https://github.com/akolk/mcp-leapy)"


class ReverseGeocoder:
    """Resolve GPS coordinates to human-readable street addresses via Nominatim."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        timeout_seconds: float = 5.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._enabled = enabled
        self._timeout = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client
        self._cache: dict[tuple[float, float], dict[str, Any]] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def reverse(self, latitude: float, longitude: float) -> dict[str, Any] | None:
        """Return a structured address summary, or None if disabled or lookup fails."""
        if not self._enabled:
            return None

        cache_key = (round(latitude, 4), round(longitude, 4))
        if cache_key in self._cache:
            return dict(self._cache[cache_key])

        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
            )

        try:
            response = await self._client.get(
                _NOMINATIM_URL,
                params={
                    "lat": f"{latitude:.6f}",
                    "lon": f"{longitude:.6f}",
                    "format": "jsonv2",
                    "addressdetails": "1",
                },
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            logger.warning("Reverse geocoding failed for (%s, %s): %s", latitude, longitude, exc)
            return None

        display_name = payload.get("display_name")
        address = payload.get("address") if isinstance(payload.get("address"), dict) else {}
        if not display_name and not address:
            return None

        city = (
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("municipality")
        )
        result: dict[str, Any] = {
            "display_name": display_name,
            "road": address.get("road"),
            "house_number": address.get("house_number"),
            "postcode": address.get("postcode"),
            "city": city,
            "country": address.get("country"),
            "country_code": address.get("country_code"),
        }
        # Strip empty keys for compact LLM output
        cleaned = {k: v for k, v in result.items() if v is not None}
        self._cache[cache_key] = cleaned
        return dict(cleaned)
