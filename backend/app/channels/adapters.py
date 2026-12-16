"""Web chat simulator and WhatsApp channel adapters with INV-15 allow-list guard."""

from __future__ import annotations

import hashlib
import hmac
import uuid

from app.channels.base import Channel, MediaRef, OutboundMessageDTO, SendResult
from app.core.config import get_settings


class WebSimChannel(Channel):
    """Simulator channel delivering messages locally into outbound_messages."""

    name = "WEB_SIM"

    def send(self, msg: OutboundMessageDTO) -> SendResult:
        del msg
        return SendResult(status="SENT", provider_message_id=f"sim-{uuid.uuid4()}")

    def fetch_media(self, ref: MediaRef) -> tuple[bytes, str]:
        raise NotImplementedError("Simulator stores media directly in media_blobs")


class WhatsAppCloudChannel(Channel):
    """WhatsApp Cloud API adapter enforcing INV-15 allow-list routing."""

    name = "WHATSAPP"

    def send(self, msg: OutboundMessageDTO) -> SendResult:
        settings = get_settings()
        if msg.to_phone not in settings.allowed_whatsapp_numbers:
            return SendResult(
                status="ROUTED_TO_SIM",
                provider_message_id=f"routed-sim-{uuid.uuid4()}",
                error=None,
            )
        if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
            return SendResult(
                status="ROUTED_TO_SIM",
                provider_message_id=f"routed-sim-{uuid.uuid4()}",
                error="WhatsApp credentials not configured; routed to simulator",
            )
        # Live Graph API posting is P1; P0 remains safe mock/sim
        return SendResult(
            status="ROUTED_TO_SIM",
            provider_message_id=f"routed-sim-{uuid.uuid4()}",
        )

    def fetch_media(self, ref: MediaRef) -> tuple[bytes, str]:
        raise NotImplementedError("WhatsApp live media fetch is P1")

    @staticmethod
    def verify_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
        """Constant-time verification of Meta X-Hub-Signature-256."""
        if not signature_header or not signature_header.startswith("sha256=") or not app_secret:
            return False
        expected = (
            "sha256=" + hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        )
        return hmac.compare_digest(signature_header, expected)
