"""Deterministic MockLLMProvider for zero-key operation and CI (INV-11)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.ids import sha256_bytes
from app.i18n.catalog import render_message
from app.llm.base import LLMProvider, LLMResult, Part
from app.llm.schemas import (
    ConfidenceX,
    DispatchSlots,
    IntentResult,
    InvoiceExtraction,
    LineX,
    NudgeDraft,
    PartyX,
    RuleAnswer,
    RuleCitationOut,
    TotalsX,
    TranslatedText,
)

_DISPATCH_KW = (
    "lorry",
    "truck",
    "dispatch",
    "vehicle",
    "send goods",
    "sending",
    "prepare eway",
    "prepare e-way",
    "create eway",
    "create e-way",
    "generate eway",
    "generate e-way",
    "kalisu",
    "kalisi",
    "hogtide",
    "ಕಳುಹಿಸಿ",
    "ಲಾರಿ",
    "ಟ್ರಕ್",
    "ಸಾಗಣೆ",
    "bhejna",
    "bhej",
    "गाड़ी",
    "लॉरी",
    "ट्रक",
)
_RULE_QUESTION_HINT_RE = re.compile(
    r"(?:\?|\b(?:what|when|why|how|can i|do i|explain|tell me|limit|threshold|validity|due date|deadline|required|needed|eligible|penalty|board|meaning)\b|ಏನು|ಹೇಗೆ|ಯಾವಾಗ|ಮಿತಿ|ಎಷ್ಟು|ನಿಯಮ|ದರ|क्या|कब|कैसे|सीमा|नियम|दर)",
    re.IGNORECASE,
)
_BILL_QUERY_RE = re.compile(
    r"(?:\b(?:this bill|in this bill|last bill|latest bill|uploaded bill|this invoice|bill details|bill summary|what is this|explain this|explain bill|what problem|what is wrong)\b|\bv0[0-2][0-9]\b)",
    re.IGNORECASE,
)
_RULE_KW = (
    "rate",
    "hsn",
    "gst",
    "gstr",
    "tax",
    "rule",
    "section",
    "itc",
    "credit",
    "claim",
    "88a",
    "igst",
    "cgst",
    "sgst",
    "cess",
    "niyama",
    "ನಿಯಮ",
    "ದರ",
    "ಜಿಎಸ್",
    "ಕ್ರೆಡಿಟ್",
    "नियम",
    "दर",
    "जीएसटी",
    "penalty",
    "board",
    "e-way bill",
    "eway bill",
    "validity",
    "threshold",
    "due date",
    "deadline",
    "reverse charge",
    "rcm",
    "needed",
)
_STATUS_KW = (
    "status",
    "summary",
    "how much",
    "eshtu",
    "kitna",
    "ಎಷ್ಟು",
    "ಸ್ಥಿತಿ",
    "कितना",
    "स्थिति",
)
_PENDING_KW = ("pending", "approve", "approval", "ಬಾಕಿ", "लंबित")
_LANG_KW = ("kannada", "hindi", "english", "language", "ಭಾಷೆ", "भाषा")
_HELP_KW = ("hi", "hello", "help", "namaste", "namaskara", "ನಮಸ್ಕಾರ", "ಸಹಾಯ", "नमस्ते", "मदद")

_VEHICLE_HINT_RE = re.compile(
    r"\b([A-Za-z]{2}[\s\-]?[0-9]{1,2}[\s\-]?[A-Za-z]{0,3}[\s\-]?[0-9]{3,4})\b"
)
_PIN_HINT_RE = re.compile(r"\b([1-9][0-9]{5})\b")
_INV_HINT_RE = re.compile(r"\b([A-Z]{2,5}[/\-][0-9\-]+[/\-][0-9]+)\b", re.IGNORECASE)
_DIST_HINT_RE = re.compile(r"\b([0-9]{1,4})\s*(?:km|kms|kilometer|kilometers)\b", re.IGNORECASE)


def _detect_script_lang(text: str) -> str:
    if any("\u0c80" <= ch <= "\u0cff" for ch in text):
        return "kn"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    lower = text.lower()
    if any(w in lower for w in ("hogtide", "kalisu", "eshtu", "niyama", "beda", "ge ")):
        return "kn"
    if any(w in lower for w in ("bhejna", "kitna", "karo", "chahiye")):
        return "hi"
    return "en"


def _load_mock_extractions() -> dict[str, dict[str, Any]]:
    settings = get_settings()
    manifest_path: Path = settings.resolve_path("data/demo_media/mock_extractions.json")
    if not manifest_path.is_file():
        return {}
    return dict(json.loads(manifest_path.read_text(encoding="utf-8")))


class MockLLMProvider(LLMProvider):
    """Deterministic local provider implementing Appendix C schemas."""

    def has_fixture(self, purpose: str, parts: list[Part]) -> bool:
        """True when an image is a known demo sample with a golden extraction fixture."""
        if purpose != "extract_invoice":
            return False
        manifest = _load_mock_extractions()
        return any(p.kind == "image" and p.data and sha256_bytes(p.data) in manifest for p in parts)

    def generate_json(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        parts: list[Part],
        schema: type[Any],
        timeout_s: float,
    ) -> LLMResult:
        del prompt_version, system, timeout_s
        text_payload = "\n".join(p.text for p in parts if p.kind == "text" and p.text)

        if purpose == "extract_invoice":
            parsed = self._mock_extract_invoice(parts, schema)
        elif purpose == "classify_intent":
            parsed = self._mock_classify_intent(text_payload)
        elif purpose == "extract_dispatch_slots":
            parsed = self._mock_extract_dispatch_slots(text_payload)
        elif purpose == "draft_supplier_nudge":
            parsed = self._mock_draft_nudge(text_payload)
        elif purpose == "answer_rule_question":
            parsed = self._mock_answer_rule(text_payload)
        elif purpose == "translate_text":
            parsed = self._mock_translate(text_payload)
        else:
            raise ValueError(f"Unsupported mock JSON purpose: {purpose!r}")

        return LLMResult(
            parsed=parsed,
            text=parsed.model_dump_json(),
            provider="mock",
            model="mock-v1",
            tokens_in=max(10, len(text_payload) // 4),
            tokens_out=64,
            est_cost_paise=0,
            latency_ms=1,
            status="MOCK",
        )

    def generate_text(
        self,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        user: str,
        max_tokens: int,
        timeout_s: float,
    ) -> LLMResult:
        del purpose, prompt_version, system, max_tokens, timeout_s
        return LLMResult(
            parsed=None,
            text=user,
            provider="mock",
            model="mock-v1",
            tokens_in=max(10, len(user) // 4),
            tokens_out=len(user) // 4,
            est_cost_paise=0,
            latency_ms=1,
            status="MOCK",
        )

    def _mock_extract_invoice(self, parts: list[Part], schema: type[Any]) -> InvoiceExtraction:
        manifest = _load_mock_extractions()
        for p in parts:
            if p.kind == "image" and p.data:
                digest = sha256_bytes(p.data)
                if digest in manifest:
                    return schema.model_validate(manifest[digest])

        # Fallback for ad-hoc uploaded images in mock smoke tests
        return InvoiceExtraction(
            doc_type="TAX_INVOICE",
            supplier=PartyX(
                name="Malaprabha Cement Distributors (Demo)",
                gstin="29ZZMFM1001A1ZT",
                state_as_printed="29-Karnataka",
                address="Belagavi, Karnataka",
            ),
            buyer=PartyX(
                name="Kittur Cement and Hardware (Demo)",
                gstin="29ZZKPK4821M1Z5",
                state_as_printed="29-Karnataka",
                address="Hubballi, Karnataka",
            ),
            invoice_no="SMOKE/26-27/0001",
            invoice_date_iso="2026-11-12",
            invoice_date_as_printed="12/11/2026",
            place_of_supply_as_printed="29-Karnataka",
            reverse_charge=False,
            lines=[
                LineX(
                    description="OPC 53 grade cement",
                    hsn_sac="2523",
                    qty="50",
                    uqc_as_printed="BAG",
                    unit_price="340.00",
                    taxable_value="17000.00",
                    gst_rate_pct="18",
                    cgst_amount="1530.00",
                    sgst_amount="1530.00",
                    igst_amount="0.00",
                    cess_amount="0.00",
                )
            ],
            totals=TotalsX(
                taxable_value="17000.00",
                cgst="1530.00",
                sgst="1530.00",
                igst="0.00",
                cess="0.00",
                round_off="0.00",
                grand_total="20060.00",
            ),
            confidence=ConfidenceX(
                supplier_gstin=0.96,
                buyer_gstin=0.97,
                invoice_no=0.95,
                invoice_date=0.95,
                taxable_value=0.97,
                tax_amounts=0.96,
                grand_total=0.98,
            ),
            image_issues=[],
            notes="Mock extraction fallback for custom uploaded bill",
        )

    def _mock_classify_intent(self, raw_payload: str) -> IntentResult:
        try:
            data = json.loads(raw_payload)
            text = str(data.get("text", raw_payload))
        except json.JSONDecodeError:
            text = raw_payload

        lower = text.lower().strip()
        lang = _detect_script_lang(text)

        is_question_like = bool(_RULE_QUESTION_HINT_RE.search(text))
        has_dispatch_kw = any(kw in lower for kw in _DISPATCH_KW) or bool(
            _VEHICLE_HINT_RE.search(text)
        )
        mentions_eway = any(w in lower for w in ("eway", "e-way", "e way", "ಇ-ವೇ", "ई-वे"))

        if _BILL_QUERY_RE.search(text) and not any(
            w in lower for w in ("rate", "rule", "section", "hsn", "gst ", "igst", "cgst", "sgst")
        ):
            return IntentResult(
                intent="BILL_QUERY",
                confidence=0.92,
                language=lang,  # type: ignore[arg-type]
                slots={"question": text},
            )

        if has_dispatch_kw and (
            _VEHICLE_HINT_RE.search(text)
            or not is_question_like
            or "dispatch" in lower
            or "lorry" in lower
            or "truck" in lower
        ):
            slots_obj = self._mock_extract_dispatch_slots(text)
            slots = {k: v for k, v in slots_obj.model_dump().items() if v is not None}
            return IntentResult(
                intent="DISPATCH_GOODS",
                confidence=0.92,
                language=lang,  # type: ignore[arg-type]
                slots=slots,
            )

        if mentions_eway and not is_question_like and not any(kw in lower for kw in _RULE_KW):
            slots_obj = self._mock_extract_dispatch_slots(text)
            slots = {k: v for k, v in slots_obj.model_dump().items() if v is not None}
            return IntentResult(
                intent="DISPATCH_GOODS",
                confidence=0.88,
                language=lang,  # type: ignore[arg-type]
                slots=slots,
            )

        if (
            any(kw in lower for kw in _RULE_KW)
            or (mentions_eway and is_question_like)
            or ("?" in lower and not any(kw in lower for kw in _STATUS_KW))
        ):
            return IntentResult(
                intent="RULE_QUESTION",
                confidence=0.90,
                language=lang,  # type: ignore[arg-type]
                slots={"question": text},
            )
        if any(kw in lower for kw in _PENDING_KW):
            return IntentResult(
                intent="LIST_PENDING",
                confidence=0.90,
                language=lang,  # type: ignore[arg-type]
                slots={},
            )
        if any(kw in lower for kw in _STATUS_KW):
            return IntentResult(
                intent="STATUS_QUERY",
                confidence=0.90,
                language=lang,  # type: ignore[arg-type]
                slots={},
            )
        if any(kw in lower for kw in _LANG_KW):
            return IntentResult(
                intent="CHANGE_LANGUAGE",
                confidence=0.88,
                language=lang,  # type: ignore[arg-type]
                slots={},
            )
        if any(lower == kw or lower.startswith(kw + " ") for kw in _HELP_KW):
            return IntentResult(
                intent="HELP_GREETING",
                confidence=0.90,
                language=lang,  # type: ignore[arg-type]
                slots={},
            )
        return IntentResult(
            intent="UNKNOWN",
            confidence=0.35,
            language=lang,  # type: ignore[arg-type]
            slots={},
        )

    def _mock_extract_dispatch_slots(self, text: str) -> DispatchSlots:
        v_match = _VEHICLE_HINT_RE.search(text)
        p_match = _PIN_HINT_RE.search(text)
        i_match = _INV_HINT_RE.search(text)
        d_match = _DIST_HINT_RE.search(text)

        lower = text.lower()
        customer = None
        for known in ("sahyadri", "navanagar", "panaji"):
            if known in lower:
                customer = {
                    "sahyadri": "Sahyadri Constructions",
                    "navanagar": "Navanagar Builders",
                    "panaji": "Panaji Interiors",
                }[known]
                break

        dest = None
        for city in ("belagavi", "belgaum", "hubballi", "dharwad", "panaji", "bengaluru", "gadag"):
            if city in lower:
                dest = "Belagavi" if city in ("belagavi", "belgaum") else city.title()
                break

        transporter = "Durga Roadlines" if "durga" in lower else None

        return DispatchSlots(
            customer_name=customer,
            invoice_no=i_match.group(1).upper() if i_match else None,
            vehicle_no_as_given=v_match.group(1).upper() if v_match else None,
            destination_place=dest,
            destination_pincode=p_match.group(1) if p_match else None,
            transporter_name=transporter,
            distance_km_as_given=d_match.group(1) if d_match else None,
        )

    def _mock_draft_nudge(self, raw_payload: str) -> NudgeDraft:
        facts = json.loads(raw_payload)
        problem = str(facts.get("problem", "NOT_YET_UPLOADED"))
        lang = str(facts.get("lang", "en"))
        invoices = facts.get("invoices", [])
        inv_parts = [
            f"{inv['invoice_no']} dated {inv['date']} for {inv['total']} (GST {inv['tax']})"
            for inv in invoices
        ]
        inv_summary = "; ".join(inv_parts)
        template_key = f"nudge.template.{problem}"
        en_msg = render_message(
            template_key,
            "en",
            supplier_name=facts["supplier_name"],
            owner_business=facts["owner_business"],
            owner_gstin=facts["owner_gstin"],
            invoice_list=inv_summary,
            deadline=facts["deadline"],
        )
        local_msg = render_message(
            template_key,
            lang,
            supplier_name=facts["supplier_name"],
            owner_business=facts["owner_business"],
            owner_gstin=facts["owner_gstin"],
            invoice_list=inv_summary,
            deadline=facts["deadline"],
        )
        return NudgeDraft(message_local=local_msg[:700], message_en=en_msg[:700])

    def _mock_answer_rule(self, raw_payload: str) -> RuleAnswer:
        payload = json.loads(raw_payload)
        chunks = payload.get("chunks", [])
        question = str(payload.get("question", "")).lower()
        as_of = str(payload.get("as_of_date", ""))
        if not chunks:
            return RuleAnswer(answerable=False, answer="", citations=[])

        norm_q = re.sub(r"\bgstr-?([123]b?)\b", r"gstr\1", question)
        norm_q = re.sub(r"\be-?way\b", "eway", norm_q)
        stopwords = {
            "what",
            "the",
            "for",
            "and",
            "can",
            "are",
            "how",
            "when",
            "does",
            "why",
            "which",
            "where",
            "who",
            "this",
            "that",
            "not",
            "gst",
            "tax",
            "rule",
            "rules",
            "explain",
            "tell",
            "about",
            "mean",
            "meaning",
        }
        q_words = {w for w in re.findall(r"[a-z0-9]{3,}", norm_q) if w not in stopwords}

        best_score: tuple[int, int, int, int, int] | None = None
        best_chunk: dict[str, Any] | None = None
        best_quote = ""

        for idx, chunk in enumerate(chunks):
            raw_text = str(chunk["text"])
            lines = [
                ln.strip()
                for ln in raw_text.splitlines()
                if ln.strip() and not ln.strip().startswith("TEST FIXTURE")
            ]
            body_text = " ".join(lines)
            norm_body = re.sub(r"\bgstr-?([123]b?)\b", r"gstr\1", body_text.lower())
            norm_body = re.sub(r"\be-?way\b", "eway", norm_body)

            chunk_overlap = sum(1 for w in q_words if w in norm_body)
            if q_words and (chunk_overlap == 0 or (len(q_words) >= 3 and chunk_overlap < 2)):
                continue

            sentences = [
                s.strip() for s in re.split(r"(?<=[.])\s+", body_text) if len(s.split()) >= 8
            ]
            if not sentences:
                candidate_s = " ".join(body_text.split()[:20])
                if len(candidate_s.split()) >= 8:
                    sentences = [candidate_s]
            for sent in sentences:
                norm_sent = re.sub(r"\bgstr-?([123]b?)\b", r"gstr\1", sent.lower())
                norm_sent = re.sub(r"\be-?way\b", "eway", norm_sent)
                sent_overlap = sum(1 for w in q_words if w in norm_sent)
                is_header_only = (
                    1
                    if (
                        (
                            (sent.startswith("Notification No.") and "dated" in sent)
                            or sent.endswith("Overview in India.")
                        )
                        and len(sent.split()) < 16
                    )
                    else 0
                )
                overview_bonus = (
                    1 if (not q_words and str(chunk.get("doc_key", "")) == "GST-OVERVIEW") else 0
                )
                explanatory_bonus = 1 if len(sent.split()) >= 14 else 0
                score = (
                    overview_bonus,
                    chunk_overlap + sent_overlap,
                    1 - is_header_only,
                    explanatory_bonus,
                    -idx,
                )
                if best_score is None or score > best_score:
                    best_score = score
                    best_chunk = chunk
                    quote_words = sent.split()
                    best_quote = " ".join(quote_words[:35]) if len(quote_words) > 35 else sent

        if best_chunk is None or not best_quote:
            return RuleAnswer(answerable=False, answer="", citations=[])

        answer = f"As of {as_of}: {best_quote}"
        return RuleAnswer(
            answerable=True,
            answer=answer,
            citations=[RuleCitationOut(chunk_id=str(best_chunk["chunk_id"]), quote=best_quote)],
        )

    def _mock_translate(self, raw_payload: str) -> TranslatedText:
        payload = json.loads(raw_payload)
        return TranslatedText(text=str(payload.get("text", "")))
