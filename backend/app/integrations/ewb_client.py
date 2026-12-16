"""HTTP client for simulated NIC E-Way Bill sandbox endpoints (INV-03)."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings
from app.integrations._transport import normalize_sync_transport


class EwbClient:
    """HTTP-only client communicating with SANDBOX_BASE_URL/ewb/v1/* (INV-03)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.sandbox_base_url).rstrip("/")
        self._api_key = api_key or settings.sandbox_api_key
        self._transport = normalize_sync_transport(transport)
        self._timeout_s = timeout_s

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self._base_url,
            headers={"X-Sandbox-Key": self._api_key},
            transport=self._transport,
            timeout=self._timeout_s,
        )

    def get_distance(self, from_pin: str, to_pin: str) -> dict[str, Any]:
        """GET /ewb/v1/distance returning km and source (SEED or HAVERSINE)."""
        with self._client() as client:
            resp = client.get(
                "/ewb/v1/distance",
                params={"from_pin": from_pin, "to_pin": to_pin},
            )
            resp.raise_for_status()
            return dict(resp.json())

    def generate_ewb(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """POST /ewb/v1/generate with Idempotency-Key returning 12-digit sandbox EWB."""
        with self._client() as client:
            resp = client.post(
                "/ewb/v1/generate",
                json=payload,
                headers={"Idempotency-Key": idempotency_key},
            )
            resp.raise_for_status()
            return dict(resp.json())
