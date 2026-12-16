"""Structured Pydantic schemas for LLM outputs (Appendix C)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PartyX(BaseModel):
    name: str | None = None
    gstin: str | None = None
    state_as_printed: str | None = None
    address: str | None = None


class LineX(BaseModel):
    description: str
    hsn_sac: str | None = None
    qty: str | None = None
    uqc_as_printed: str | None = None
    unit_price: str | None = None
    taxable_value: str | None = None
    gst_rate_pct: str | None = None
    cgst_amount: str | None = None
    sgst_amount: str | None = None
    igst_amount: str | None = None
    cess_amount: str | None = None


class TotalsX(BaseModel):
    taxable_value: str | None = None
    cgst: str | None = None
    sgst: str | None = None
    igst: str | None = None
    cess: str | None = None
    round_off: str | None = None
    grand_total: str | None = None


class ConfidenceX(BaseModel):
    supplier_gstin: float = Field(ge=0.0, le=1.0)
    buyer_gstin: float = Field(ge=0.0, le=1.0)
    invoice_no: float = Field(ge=0.0, le=1.0)
    invoice_date: float = Field(ge=0.0, le=1.0)
    taxable_value: float = Field(ge=0.0, le=1.0)
    tax_amounts: float = Field(ge=0.0, le=1.0)
    grand_total: float = Field(ge=0.0, le=1.0)


class InvoiceExtraction(BaseModel):
    doc_type: Literal[
        "TAX_INVOICE",
        "BILL_OF_SUPPLY",
        "CREDIT_NOTE",
        "DEBIT_NOTE",
        "DELIVERY_CHALLAN",
        "CASH_MEMO",
        "ESTIMATE_OR_QUOTATION",
        "NOT_A_BILL",
    ]
    supplier: PartyX
    buyer: PartyX
    invoice_no: str | None = None
    invoice_date_iso: str | None = None
    invoice_date_as_printed: str | None = None
    place_of_supply_as_printed: str | None = None
    reverse_charge: bool | None = None
    lines: list[LineX] = Field(default_factory=list)
    totals: TotalsX
    confidence: ConfidenceX
    image_issues: list[
        Literal[
            "BLURRY",
            "CUT_OFF",
            "GLARE",
            "HANDWRITTEN",
            "MULTI_PAGE_PARTIAL",
            "ROTATED",
            "LOW_LIGHT",
        ]
    ] = Field(default_factory=list)
    notes: str | None = None


class IntentResult(BaseModel):
    intent: Literal[
        "DISPATCH_GOODS",
        "RULE_QUESTION",
        "BILL_QUERY",
        "STATUS_QUERY",
        "LIST_PENDING",
        "CHANGE_LANGUAGE",
        "HELP_GREETING",
        "SALES_SUMMARY_ENTRY",
        "UNKNOWN",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    language: Literal["kn", "hi", "en", "other"]
    slots: dict[str, str] = Field(default_factory=dict)


class DispatchSlots(BaseModel):
    customer_name: str | None = None
    invoice_no: str | None = None
    vehicle_no_as_given: str | None = None
    destination_place: str | None = None
    destination_pincode: str | None = None
    transporter_name: str | None = None
    distance_km_as_given: str | None = None


class NudgeDraft(BaseModel):
    message_local: str
    message_en: str


class RuleCitationOut(BaseModel):
    chunk_id: str
    quote: str


class RuleAnswer(BaseModel):
    answerable: bool
    answer: str
    citations: list[RuleCitationOut] = Field(default_factory=list)


class VoiceSummaryScript(BaseModel):
    script: str


class TranslatedText(BaseModel):
    text: str
