"""Channel protocol and normalized message dataclasses (Section 9.1)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol


@dataclass(frozen=True)
class Button:
    id: str
    title: str  # max 20 chars


@dataclass(frozen=True)
class MediaRef:
    media_id: uuid.UUID | None = None
    provider_media_id: str | None = None
    mime: str = "application/octet-stream"


@dataclass(frozen=True)
class InboundMessageDTO:
    channel: Literal["WEB_SIM", "WHATSAPP"]
    provider_message_id: str
    from_phone: str
    received_at: datetime
    kind: Literal["TEXT", "IMAGE", "DOCUMENT", "AUDIO", "INTERACTIVE", "OTHER"]
    text: str | None = None
    media_ref: MediaRef | None = None
    interactive_payload: str | None = None


@dataclass(frozen=True)
class OutboundMessageDTO:
    to_phone: str
    audience: Literal["OWNER", "ACCOUNTANT", "SUPPLIER", "TRANSPORTER"]
    kind: Literal["TEXT", "BUTTONS", "AUDIO", "DOCUMENT"]
    body: str
    buttons: tuple[Button, ...] = ()
    media_id: uuid.UUID | None = None


@dataclass(frozen=True)
class SendResult:
    status: Literal["SENT", "ROUTED_TO_SIM", "FAILED"]
    provider_message_id: str | None = None
    error: str | None = None


class Channel(Protocol):
    name: str

    def send(self, msg: OutboundMessageDTO) -> SendResult: ...
    def fetch_media(self, ref: MediaRef) -> tuple[bytes, str]: ...
