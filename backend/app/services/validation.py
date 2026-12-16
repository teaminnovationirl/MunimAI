"""Deterministic invoice validation rules V001-V020 (Section 8.1.4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.db.models.rules import RulesDoc
from app.domain.due_dates import itc_claim_deadline_for_fy
from app.domain.gstin import classify_gstin, gstin_state_code
from app.domain.periods import Period, format_date_display, parse_date_day_first
from app.domain.state_codes import is_valid_state_code
from app.domain.taxmath import compute_line_tax
from app.services.rules import get_rate

ROUND_TOLERANCE_PAISE = 100


@dataclass(frozen=True)
class NormalizedLine:
    line_no: int
    description: str
    hsn_sac: str | None
    taxable_paise: int
    rate_bp: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int


@dataclass(frozen=True)
class NormalizedInvoiceInput:
    business_gstin: str
    direction: str  # PURCHASE | SALE
    doc_type: str  # TAX_INVOICE | BILL_OF_SUPPLY | ...
    supplier_gstin: str | None
    buyer_gstin: str | None
    invoice_no: str
    invoice_date: date | None
    invoice_date_as_printed: str | None
    place_of_supply: str | None
    pos_missing: bool
    supply_type: str | None
    reverse_charge: bool
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int
    round_off_paise: int
    total_paise: int
    lines: list[NormalizedLine]
    low_confidence_fields: list[str] = field(default_factory=list)
    is_duplicate: bool = False


@dataclass(frozen=True)
class ValidationFindingSpec:
    code: str
    severity: str  # INFO | WARN | ERROR
    params: dict[str, Any]
    doc_key: str | None = None
    rules_doc_id: uuid.UUID | None = None
    rule_verified: bool = False


def _lookup_doc(db: Session, doc_key: str | None) -> tuple[uuid.UUID | None, bool]:
    if not doc_key:
        return None, False
    doc = db.scalar(select(RulesDoc).where(RulesDoc.doc_key == doc_key))
    if doc is None:
        return None, False
    return doc.id, bool(doc.verified)


def validate_invoice(db: Session, inv: NormalizedInvoiceInput) -> list[ValidationFindingSpec]:
    """Run deterministic invoice validation rules V001..V020 (Section 8.1.4)."""
    findings: list[ValidationFindingSpec] = []
    today_ist = clock.today_ist(session=db)

    r46_id, r46_ver = _lookup_doc(db, "CGST-RULES-R46")
    s16_id, s16_ver = _lookup_doc(db, "CGST-ACT-S16")
    s78_id, s78_ver = _lookup_doc(db, "IGST-ACT-S7-S8")

    # V015 NOT_AN_INVOICE
    if inv.doc_type in ("DELIVERY_CHALLAN", "CASH_MEMO", "ESTIMATE_OR_QUOTATION", "NOT_A_BILL"):
        findings.append(
            ValidationFindingSpec(
                code="V015",
                severity="WARN",
                params={"doc_type": inv.doc_type},
            )
        )
        return findings

    # V014 BILL_OF_SUPPLY
    if inv.doc_type == "BILL_OF_SUPPLY":
        findings.append(ValidationFindingSpec(code="V014", severity="INFO", params={}))

    # V001 GSTIN_INVALID
    for role, gstin_val in (("supplier", inv.supplier_gstin), ("buyer", inv.buyer_gstin)):
        if gstin_val:
            cls = classify_gstin(gstin_val)
            if cls == "UNSUPPORTED_TYPE":
                findings.append(
                    ValidationFindingSpec(
                        code="V001",
                        severity="WARN",
                        params={
                            "field": f"{role}_gstin",
                            "gstin": gstin_val,
                            "reason": "unsupported GSTIN type",
                        },
                    )
                )
            elif cls == "INVALID":
                findings.append(
                    ValidationFindingSpec(
                        code="V001",
                        severity="ERROR",
                        params={
                            "field": f"{role}_gstin",
                            "gstin": gstin_val,
                            "reason": "invalid GSTIN",
                        },
                    )
                )

    # V002 MANDATORY_MISSING
    if inv.doc_type == "TAX_INVOICE":
        missing: list[str] = []
        if not inv.supplier_gstin:
            missing.append("supplier_gstin")
        if not inv.invoice_no:
            missing.append("invoice_no")
        if inv.invoice_date is None:
            missing.append("invoice_date")
        if inv.taxable_paise <= 0:
            missing.append("taxable_value")
        any_rate_positive = any(ln.rate_bp > 0 for ln in inv.lines)
        if any_rate_positive and (inv.cgst_paise + inv.sgst_paise + inv.igst_paise) == 0:
            missing.append("tax_amounts")
        if missing:
            findings.append(
                ValidationFindingSpec(
                    code="V002",
                    severity="ERROR",
                    params={"missing_fields": missing},
                    doc_key="CGST-RULES-R46",
                    rules_doc_id=r46_id,
                    rule_verified=r46_ver,
                )
            )

    # V003 BUYER_NOT_THIS_BUSINESS
    if inv.direction == "PURCHASE" and (
        not inv.buyer_gstin or inv.buyer_gstin != inv.business_gstin
    ):
        findings.append(
            ValidationFindingSpec(
                code="V003",
                severity="ERROR",
                params={"expected_gstin": inv.business_gstin, "found_gstin": inv.buyer_gstin},
                doc_key="CGST-RULES-R46",
                rules_doc_id=r46_id,
                rule_verified=r46_ver,
            )
        )

    # V004 DATE_IN_FUTURE
    if inv.invoice_date is not None and inv.invoice_date > today_ist:
        findings.append(
            ValidationFindingSpec(
                code="V004",
                severity="ERROR",
                params={
                    "invoice_date": inv.invoice_date.isoformat(),
                    "today": today_ist.isoformat(),
                },
            )
        )

    # V005 INVOICE_NO_TOO_LONG
    if len(inv.invoice_no) > 16:
        findings.append(
            ValidationFindingSpec(
                code="V005",
                severity="WARN",
                params={"invoice_no": inv.invoice_no, "length": len(inv.invoice_no), "max_len": 16},
                doc_key="CGST-RULES-R46",
                rules_doc_id=r46_id,
                rule_verified=r46_ver,
            )
        )

    # V006 LINE_SUM_MISMATCH
    if inv.lines:
        line_sum = sum(ln.taxable_paise for ln in inv.lines)
        if abs(line_sum - inv.taxable_paise) > ROUND_TOLERANCE_PAISE:
            findings.append(
                ValidationFindingSpec(
                    code="V006",
                    severity="WARN",
                    params={"line_sum_paise": line_sum, "invoice_taxable_paise": inv.taxable_paise},
                )
            )

    # V007 TAX_ARITHMETIC_MISMATCH & V010 RATE_MISMATCH & V011 RATE_UNKNOWN & V012 HSN_INVALID
    rate_mismatches_seen: set[tuple[str, int, int]] = set()
    for ln in inv.lines:
        hsn_digits = "".join(ch for ch in (ln.hsn_sac or "") if ch.isdigit())
        if inv.doc_type == "TAX_INVOICE" and (not hsn_digits or len(hsn_digits) not in (4, 6, 8)):
            findings.append(
                ValidationFindingSpec(
                    code="V012",
                    severity="WARN",
                    params={"line_no": ln.line_no, "hsn_sac": ln.hsn_sac},
                )
            )

        if inv.supply_type in ("INTRA", "INTER"):
            expected_split = compute_line_tax(ln.taxable_paise, ln.rate_bp, inv.supply_type)  # type: ignore[arg-type]
            if (
                abs(ln.cgst_paise - expected_split.cgst_paise) > ROUND_TOLERANCE_PAISE
                or abs(ln.sgst_paise - expected_split.sgst_paise) > ROUND_TOLERANCE_PAISE
                or abs(ln.igst_paise - expected_split.igst_paise) > ROUND_TOLERANCE_PAISE
            ):
                findings.append(
                    ValidationFindingSpec(
                        code="V007",
                        severity="WARN",
                        params={"line_no": ln.line_no, "rate_bp": ln.rate_bp},
                    )
                )

        if (
            inv.doc_type == "TAX_INVOICE"
            and hsn_digits
            and len(hsn_digits) in (4, 6, 8)
            and inv.invoice_date
        ):
            rate_res = get_rate(db, hsn_digits, inv.invoice_date)
            if rate_res is None:
                findings.append(
                    ValidationFindingSpec(
                        code="V011",
                        severity="INFO",
                        params={"hsn": hsn_digits, "invoice_date": inv.invoice_date.isoformat()},
                    )
                )
            elif ln.rate_bp != rate_res.rate_bp:
                key = (hsn_digits, ln.rate_bp, rate_res.rate_bp)
                if key not in rate_mismatches_seen:
                    rate_mismatches_seen.add(key)
                    scope = inv.supply_type if inv.supply_type in ("INTRA", "INTER") else "INTRA"
                    expected_tax = compute_line_tax(
                        ln.taxable_paise,
                        rate_res.rate_bp,
                        scope,  # type: ignore[arg-type]
                    ).total_tax_paise
                    charged_tax = ln.cgst_paise + ln.sgst_paise + ln.igst_paise
                    findings.append(
                        ValidationFindingSpec(
                            code="V010",
                            severity="WARN",
                            params={
                                "hsn": hsn_digits,
                                "charged_bp": ln.rate_bp,
                                "expected_bp": rate_res.rate_bp,
                                "excess_paise": charged_tax - expected_tax,
                                "effective_from": rate_res.effective_from.isoformat(),
                                "doc_key": rate_res.doc_key,
                                "citation": rate_res.doc_number or rate_res.doc_key,
                            },
                            doc_key=rate_res.doc_key,
                            rules_doc_id=rate_res.rules_doc_id,
                            rule_verified=rate_res.verified,
                        )
                    )

    # V008 TOTAL_MISMATCH
    computed_total = (
        inv.taxable_paise
        + inv.cgst_paise
        + inv.sgst_paise
        + inv.igst_paise
        + inv.cess_paise
        + inv.round_off_paise
    )
    if abs(computed_total - inv.total_paise) > ROUND_TOLERANCE_PAISE:
        findings.append(
            ValidationFindingSpec(
                code="V008",
                severity="WARN",
                params={
                    "computed_total_paise": computed_total,
                    "printed_total_paise": inv.total_paise,
                },
            )
        )

    # V009 TAX_HEAD_WRONG
    sup_state = (
        gstin_state_code(inv.supplier_gstin)
        if inv.supplier_gstin and len(inv.supplier_gstin) >= 2
        else None
    )
    pos = inv.place_of_supply
    if sup_state and pos and is_valid_state_code(sup_state) and is_valid_state_code(pos):
        expected_scope = "INTRA" if sup_state == pos else "INTER"
        has_igst = inv.igst_paise > 0
        has_cgst_sgst = (inv.cgst_paise + inv.sgst_paise) > 0
        if (expected_scope == "INTRA" and has_igst) or (
            expected_scope == "INTER" and has_cgst_sgst
        ):
            findings.append(
                ValidationFindingSpec(
                    code="V009",
                    severity="ERROR",
                    params={
                        "expected_scope": expected_scope,
                        "supplier_state": sup_state,
                        "pos": pos,
                        "igst_paise": inv.igst_paise,
                        "cgst_paise": inv.cgst_paise,
                        "sgst_paise": inv.sgst_paise,
                    },
                    doc_key="IGST-ACT-S7-S8",
                    rules_doc_id=s78_id,
                    rule_verified=s78_ver,
                )
            )

    # V013 ITC_TIME_LIMIT
    if (
        inv.direction == "PURCHASE"
        and inv.doc_type == "TAX_INVOICE"
        and inv.invoice_date is not None
    ):
        fy = Period.from_date(inv.invoice_date).fy()
        deadline = itc_claim_deadline_for_fy(fy)
        if today_ist > deadline:
            findings.append(
                ValidationFindingSpec(
                    code="V013",
                    severity="WARN",
                    params={"fy": fy, "deadline": format_date_display(deadline)},
                    doc_key="CGST-ACT-S16",
                    rules_doc_id=s16_id,
                    rule_verified=s16_ver,
                )
            )
        elif today_ist >= deadline - timedelta(days=30):
            findings.append(
                ValidationFindingSpec(
                    code="V013",
                    severity="INFO",
                    params={"fy": fy, "deadline": format_date_display(deadline)},
                    doc_key="CGST-ACT-S16",
                    rules_doc_id=s16_id,
                    rule_verified=s16_ver,
                )
            )

    # V016 DUPLICATE_INVOICE
    if inv.is_duplicate:
        findings.append(
            ValidationFindingSpec(
                code="V016",
                severity="WARN",
                params={"invoice_no": inv.invoice_no},
            )
        )

    # V017 LOW_CONFIDENCE
    if inv.low_confidence_fields:
        findings.append(
            ValidationFindingSpec(
                code="V017",
                severity="WARN",
                params={"fields": inv.low_confidence_fields},
            )
        )

    # V018 DATE_AMBIGUOUS
    if inv.invoice_date_as_printed and inv.invoice_date is not None:
        parsed_day_first = parse_date_day_first(inv.invoice_date_as_printed)
        if parsed_day_first is not None and parsed_day_first != inv.invoice_date:
            findings.append(
                ValidationFindingSpec(
                    code="V018",
                    severity="WARN",
                    params={
                        "printed": inv.invoice_date_as_printed,
                        "parsed_day_first": parsed_day_first.isoformat(),
                        "iso": inv.invoice_date.isoformat(),
                    },
                )
            )

    # V019 POS_MISSING
    if inv.pos_missing:
        findings.append(ValidationFindingSpec(code="V019", severity="WARN", params={}))

    # V020 REVERSE_CHARGE
    if inv.reverse_charge:
        findings.append(ValidationFindingSpec(code="V020", severity="INFO", params={}))

    return findings
