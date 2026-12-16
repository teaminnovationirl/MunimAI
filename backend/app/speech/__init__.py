"""Speech gateway protocol and mock adapter (Section 9.5, INV-11)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Protocol

from app.core.config import get_settings
from app.core.ids import sha256_bytes


@dataclass(frozen=True)
class Transcript:
    text: str
    lang: Literal["kn", "hi", "en"]
    confidence: float = 0.95


class SpeechProvider(Protocol):
    def transcribe(self, audio_bytes: bytes, lang: Literal["kn", "hi", "en"]) -> Transcript: ...
    def synthesize(
        self, text: str, lang: Literal["kn", "hi", "en"], voice: str = "female"
    ) -> bytes: ...


class MockSpeechProvider:
    """Mock speech adapter reading data/demo_media/voice/manifest.json by SHA-256."""

    def transcribe(self, audio_bytes: bytes, lang: Literal["kn", "hi", "en"]) -> Transcript:
        settings = get_settings()
        manifest_path = settings.resolve_path("data/demo_media/voice/manifest.json")
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            digest = sha256_bytes(audio_bytes)
            if digest in manifest:
                entry = manifest[digest]
                return Transcript(text=str(entry["text"]), lang=entry.get("lang", lang))
            if "default_kn" in manifest:
                entry = manifest["default_kn"]
                return Transcript(text=str(entry["text"]), lang=entry.get("lang", lang))
        return Transcript(text="Help", lang=lang)

    def synthesize(
        self, text: str, lang: Literal["kn", "hi", "en"], voice: str = "female"
    ) -> bytes:
        del text, lang, voice
        # Minimal valid RIFF WAV header (44 bytes silence) for mock TTS
        return (
            b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
            b"\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
        )


speech_gateway: SpeechProvider = MockSpeechProvider()
