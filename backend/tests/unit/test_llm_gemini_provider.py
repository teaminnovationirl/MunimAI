"""Gemini live provider and gateway routing (live only for allow-listed purposes)."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest
import respx

from app.core.config import get_settings
from app.llm import gateway as gateway_module
from app.llm.base import LLMResult, Part
from app.llm.gateway import LLMGateway
from app.llm.providers.gemini import GeminiProvider, GeminiProviderError, estimate_cost_paise
from app.llm.schemas import IntentResult, InvoiceExtraction

BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL = "gemini-test-flash"
URL = f"{BASE}/models/{MODEL}:generateContent"
FAKE_KEY = "test-key-not-real-123"

EXTRACTION: dict[str, Any] = {
    "doc_type": "TAX_INVOICE",
    "supplier": {"name": "Shree Traders", "gstin": "29ABCDE1234F1Z5"},
    "buyer": {"name": "Kittur Cement"},
    "invoice_no": "ST/101",
    "invoice_date_iso": "2026-11-12",
    "lines": [{"description": "Cement 50kg", "hsn_sac": "2523", "taxable_value": "10000"}],
    "totals": {"taxable_value": "10000", "cgst": "900", "sgst": "900", "grand_total": "11800"},
    "confidence": {
        "supplier_gstin": 0.95,
        "buyer_gstin": 0.5,
        "invoice_no": 0.97,
        "invoice_date": 0.96,
        "taxable_value": 0.93,
        "tax_amounts": 0.92,
        "grand_total": 0.97,
    },
}


def _ok(text: str, tin: int = 1200, tout: int = 300) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": tin, "candidatesTokenCount": tout},
        },
    )


def _provider(max_retries: int = 0) -> GeminiProvider:
    return GeminiProvider(
        api_key=FAKE_KEY,
        model_vision=MODEL,
        model_text=MODEL,
        base_url=BASE,
        max_retries=max_retries,
        backoff_s=0.0,
    )


def _extract(p: GeminiProvider) -> LLMResult:
    return p.generate_json(
        purpose="extract_invoice",
        prompt_version="v1",
        system="Read the bill.",
        parts=[Part(kind="image", data=b"\xff\xd8fake-jpeg", mime_type="image/jpeg")],
        schema=InvoiceExtraction,
        timeout_s=5.0,
    )


@respx.mock
def test_generate_json_sends_image_and_parses_json() -> None:
    route = respx.post(URL).mock(return_value=_ok(json.dumps(EXTRACTION)))
    res = _extract(_provider())

    assert res.status == "OK"
    assert res.provider == "gemini"
    assert res.model == MODEL
    assert res.parsed == EXTRACTION
    assert (res.tokens_in, res.tokens_out) == (1200, 300)
    assert res.est_cost_paise == estimate_cost_paise(1200, 300)

    sent = route.calls.last.request
    assert sent.headers["x-goog-api-key"] == FAKE_KEY
    assert FAKE_KEY not in str(sent.url)
    body = json.loads(sent.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    inline = body["contents"][0]["parts"][0]["inlineData"]
    assert inline == {
        "mimeType": "image/jpeg",
        "data": base64.b64encode(b"\xff\xd8fake-jpeg").decode(),
    }
    assert "InvoiceExtraction" in body["systemInstruction"]["parts"][0]["text"]


@respx.mock
def test_generate_json_strips_markdown_fences() -> None:
    respx.post(URL).mock(return_value=_ok("```json\n" + json.dumps(EXTRACTION) + "\n```"))
    assert _extract(_provider()).parsed == EXTRACTION


@respx.mock
def test_invalid_json_returns_none_so_gateway_repairs() -> None:
    respx.post(URL).mock(return_value=_ok("not json at all"))
    res = _extract(_provider())
    assert res.parsed is None
    assert res.text == "not json at all"


@respx.mock
def test_retries_on_429_then_succeeds() -> None:
    route = respx.post(URL).mock(
        side_effect=[httpx.Response(429, json={"error": {"message": "quota"}}), _ok("{}")]
    )
    res = _extract(_provider(max_retries=1))
    assert route.call_count == 2
    assert res.parsed == {}


@respx.mock
def test_client_error_raises_without_leaking_key() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(400, json={"error": {"message": f"bad request {FAKE_KEY}"}})
    )
    with pytest.raises(GeminiProviderError) as exc_info:
        _extract(_provider(max_retries=3))
    assert "400" in str(exc_info.value)
    assert FAKE_KEY not in str(exc_info.value)


def test_estimate_cost_is_integer_paise() -> None:
    assert estimate_cost_paise(0, 0) == 0
    assert estimate_cost_paise(1000, 500) == 14
    assert isinstance(estimate_cost_paise(1, 1), int)


class _RecordingLive:
    def __init__(self) -> None:
        self.purposes: list[str] = []

    def generate_json(self, *, purpose: str, **_: Any) -> LLMResult:
        self.purposes.append(purpose)
        return LLMResult(parsed=EXTRACTION, text=None, provider="fake", model="fake-1")

    def generate_text(self, **_: Any) -> LLMResult:  # pragma: no cover - unused
        raise AssertionError("not used")


@pytest.fixture
def live_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    patched = get_settings().model_copy(
        update={"llm_mode": "live", "llm_live_purposes": "extract_invoice"}
    )
    monkeypatch.setattr(gateway_module, "get_settings", lambda: patched)


@pytest.mark.usefixtures("live_settings")
def test_gateway_sends_only_allow_listed_purposes_live() -> None:
    live = _RecordingLive()
    gw = LLMGateway(live_provider=live)

    intent, intent_res = gw.generate_json(
        None,
        business_id=None,
        purpose="classify_intent",
        prompt_version="v1",
        parts=[Part(kind="text", text="hello")],
        schema=IntentResult,
    )
    assert intent_res.provider == "mock"
    assert isinstance(intent, IntentResult)

    extraction, res = gw.generate_json(
        None,
        business_id=None,
        purpose="extract_invoice",
        prompt_version="v1",
        parts=[Part(kind="image", data=b"unknown-judge-photo", mime_type="image/jpeg")],
        schema=InvoiceExtraction,
    )
    assert res.provider == "fake"
    assert extraction.invoice_no == "ST/101"
    assert live.purposes == ["extract_invoice"]


@pytest.mark.usefixtures("live_settings")
def test_gateway_keeps_demo_sample_bills_on_golden_fixture() -> None:
    manifest = json.loads(
        get_settings().resolve_path("data/demo_media/mock_extractions.json").read_text("utf-8")
    )
    if not manifest:
        pytest.skip("no demo fixtures generated")
    sample_path = get_settings().resolve_path("data/demo_media/P6.jpg")
    live = _RecordingLive()
    gw = LLMGateway(live_provider=live)
    _, res = gw.generate_json(
        None,
        business_id=None,
        purpose="extract_invoice",
        prompt_version="v1",
        parts=[Part(kind="image", data=sample_path.read_bytes(), mime_type="image/jpeg")],
        schema=InvoiceExtraction,
    )
    assert res.provider == "mock"
    assert live.purposes == []
