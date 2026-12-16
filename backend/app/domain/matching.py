"""Pure ITC reconciliation matching engine (Section 8.2.2 & 8.2.3).

Zero framework, database, or network imports. All money in integer paise.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from rapidfuzz import fuzz

from app.domain.gstin import gstin_state_code
from app.domain.state_codes import is_valid_state_code

ReconBasis = Literal["IMS_LIVE", "GSTR2B"]
MatchType = Literal["EXACT", "FUZZY", "NONE"]
ReconCategory = Literal[
    "MATCHED",
    "VALUE_MISMATCH",
    "TAX_HEAD_MISMATCH",
    "ITC_UNAVAILABLE",
    "REJECTED_IN_IMS",
    "NOT_YET_UPLOADED",
    "MISSING_IN_2B",
    "MISSING_IN_BOOKS",
    "GSTIN_MISMATCH",
]
RecommendedImsAction = Literal["ACCEPT", "PENDING", "REJECT"]


@dataclass(frozen=True)
class BookPurchase:
    id: str
    supplier_gstin: str
    supplier_name: str
    invoice_no: str
    invoice_no_norm: str
    invoice_date: date
    place_of_supply: str
    taxable_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int

    @property
    def tax_total_paise(self) -> int:
        return self.igst_paise + self.cgst_paise + self.sgst_paise + self.cess_paise


@dataclass(frozen=True)
class PortalPurchase:
    id: str
    supplier_gstin: str
    supplier_name: str
    invoice_no: str
    invoice_no_norm: str
    invoice_date: date
    place_of_supply: str
    taxable_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int
    itc_available: bool = True
    itc_unavailable_reason: str | None = None
    ims_action: str = "NO_ACTION"

    @property
    def tax_total_paise(self) -> int:
        return self.igst_paise + self.cgst_paise + self.sgst_paise + self.cess_paise


def _empty_details() -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class MatchedReconItem:
    case_key: str
    invoice_id: str | None
    portal_record_id: str | None
    supplier_gstin: str
    supplier_name: str
    invoice_no: str
    category: ReconCategory
    match_type: MatchType
    itc_books_paise: int
    itc_portal_paise: int
    itc_at_risk_paise: int
    itc_claimable_paise: int
    itc_unconfirmed_paise: int
    claimable_igst_paise: int
    claimable_cgst_paise: int
    claimable_sgst_paise: int
    claimable_cess_paise: int
    recommended_ims_action: RecommendedImsAction | None
    details: dict[str, Any] = field(default_factory=_empty_details)


@dataclass(frozen=True)
class ReconMatchResult:
    items: tuple[MatchedReconItem, ...]
    counts_by_category: dict[str, int]
    at_risk_by_category: dict[str, int]
    total_at_risk_paise: int
    total_unconfirmed_paise: int
    claimable_igst_paise: int
    claimable_cgst_paise: int
    claimable_sgst_paise: int
    claimable_cess_paise: int
    portal_2b_igst_paise: int
    portal_2b_cgst_paise: int
    portal_2b_sgst_paise: int
    portal_2b_cess_paise: int

    @property
    def total_claimable_paise(self) -> int:
        return (
            self.claimable_igst_paise
            + self.claimable_cgst_paise
            + self.claimable_sgst_paise
            + self.claimable_cess_paise
        )

    @property
    def total_portal_2b_paise(self) -> int:
        return (
            self.portal_2b_igst_paise
            + self.portal_2b_cgst_paise
            + self.portal_2b_sgst_paise
            + self.portal_2b_cess_paise
        )


def _trailing_digits(norm: str) -> str:
    digits = ""
    for ch in reversed(norm):
        if ch.isdigit():
            digits = ch + digits
        else:
            break
    return digits


def _is_fuzzy_candidate(b: BookPurchase, p: PortalPurchase) -> tuple[bool, float]:
    if b.supplier_gstin != p.supplier_gstin:
        return False, 0.0
    if abs((b.invoice_date - p.invoice_date).days) > 3:
        return False, 0.0
    tax_tol = max(100, (b.taxable_paise + 99) // 100)
    if abs(b.taxable_paise - p.taxable_paise) > tax_tol:
        return False, 0.0

    score = float(fuzz.ratio(b.invoice_no_norm, p.invoice_no_norm))
    b_tail = _trailing_digits(b.invoice_no_norm)
    p_tail = _trailing_digits(p.invoice_no_norm)
    tail_match = len(b_tail) >= 3 and b_tail == p_tail
    if score >= 90.0 or tail_match:
        return True, max(score, 90.0 if tail_match else score)
    return False, 0.0


def _portal_has_wrong_tax_head(p: PortalPurchase) -> bool:
    if len(p.supplier_gstin) < 2:
        return False
    sup_state = gstin_state_code(p.supplier_gstin)
    if not is_valid_state_code(sup_state) or not is_valid_state_code(p.place_of_supply):
        return False
    expected_intra = sup_state == p.place_of_supply
    if expected_intra and p.igst_paise > 0:
        return True
    return bool(not expected_intra and (p.cgst_paise + p.sgst_paise) > 0)


def _classify_pair(
    *,
    period: str,
    b: BookPurchase,
    p: PortalPurchase,
    match_type: MatchType,
    tolerance_paise: int,
    fuzzy_score: float | None = None,
) -> MatchedReconItem:
    case_key = f"{b.supplier_gstin}:{b.invoice_no_norm}:{period}"
    details: dict[str, Any] = {
        "books_taxable_paise": b.taxable_paise,
        "portal_taxable_paise": p.taxable_paise,
        "books_tax_paise": b.tax_total_paise,
        "portal_tax_paise": p.tax_total_paise,
    }
    if match_type == "FUZZY":
        details["needs_confirmation"] = True
        details["fuzzy_score"] = fuzzy_score

    if p.ims_action == "REJECTED":
        return MatchedReconItem(
            case_key=case_key,
            invoice_id=b.id,
            portal_record_id=p.id,
            supplier_gstin=b.supplier_gstin,
            supplier_name=b.supplier_name or p.supplier_name,
            invoice_no=b.invoice_no,
            category="REJECTED_IN_IMS",
            match_type=match_type,
            itc_books_paise=b.tax_total_paise,
            itc_portal_paise=p.tax_total_paise,
            itc_at_risk_paise=p.tax_total_paise,
            itc_claimable_paise=0,
            itc_unconfirmed_paise=0,
            claimable_igst_paise=0,
            claimable_cgst_paise=0,
            claimable_sgst_paise=0,
            claimable_cess_paise=0,
            recommended_ims_action=None,
            details=details,
        )

    if not p.itc_available:
        details["itc_unavailable_reason"] = p.itc_unavailable_reason
        return MatchedReconItem(
            case_key=case_key,
            invoice_id=b.id,
            portal_record_id=p.id,
            supplier_gstin=b.supplier_gstin,
            supplier_name=b.supplier_name or p.supplier_name,
            invoice_no=b.invoice_no,
            category="ITC_UNAVAILABLE",
            match_type=match_type,
            itc_books_paise=b.tax_total_paise,
            itc_portal_paise=p.tax_total_paise,
            itc_at_risk_paise=p.tax_total_paise,
            itc_claimable_paise=0,
            itc_unconfirmed_paise=0,
            claimable_igst_paise=0,
            claimable_cgst_paise=0,
            claimable_sgst_paise=0,
            claimable_cess_paise=0,
            recommended_ims_action="PENDING",
            details=details,
        )

    if _portal_has_wrong_tax_head(p):
        return MatchedReconItem(
            case_key=case_key,
            invoice_id=b.id,
            portal_record_id=p.id,
            supplier_gstin=b.supplier_gstin,
            supplier_name=b.supplier_name or p.supplier_name,
            invoice_no=b.invoice_no,
            category="TAX_HEAD_MISMATCH",
            match_type=match_type,
            itc_books_paise=b.tax_total_paise,
            itc_portal_paise=p.tax_total_paise,
            itc_at_risk_paise=p.tax_total_paise,
            itc_claimable_paise=0,
            itc_unconfirmed_paise=0,
            claimable_igst_paise=0,
            claimable_cgst_paise=0,
            claimable_sgst_paise=0,
            claimable_cess_paise=0,
            recommended_ims_action="PENDING",
            details=details,
        )

    value_differs = any(
        abs(bv - pv) > tolerance_paise
        for bv, pv in (
            (b.taxable_paise, p.taxable_paise),
            (b.igst_paise, p.igst_paise),
            (b.cgst_paise, p.cgst_paise),
            (b.sgst_paise, p.sgst_paise),
            (b.cess_paise, p.cess_paise),
        )
    )
    if value_differs:
        c_igst = min(b.igst_paise, p.igst_paise)
        c_cgst = min(b.cgst_paise, p.cgst_paise)
        c_sgst = min(b.sgst_paise, p.sgst_paise)
        c_cess = min(b.cess_paise, p.cess_paise)
        claimable = c_igst + c_cgst + c_sgst + c_cess
        at_risk = max(0, b.tax_total_paise - p.tax_total_paise)
        rec_action: RecommendedImsAction = (
            "ACCEPT" if p.tax_total_paise <= b.tax_total_paise else "PENDING"
        )
        return MatchedReconItem(
            case_key=case_key,
            invoice_id=b.id,
            portal_record_id=p.id,
            supplier_gstin=b.supplier_gstin,
            supplier_name=b.supplier_name or p.supplier_name,
            invoice_no=b.invoice_no,
            category="VALUE_MISMATCH",
            match_type=match_type,
            itc_books_paise=b.tax_total_paise,
            itc_portal_paise=p.tax_total_paise,
            itc_at_risk_paise=at_risk,
            itc_claimable_paise=claimable,
            itc_unconfirmed_paise=0,
            claimable_igst_paise=c_igst,
            claimable_cgst_paise=c_cgst,
            claimable_sgst_paise=c_sgst,
            claimable_cess_paise=c_cess,
            recommended_ims_action=rec_action,
            details=details,
        )

    return MatchedReconItem(
        case_key=case_key,
        invoice_id=b.id,
        portal_record_id=p.id,
        supplier_gstin=b.supplier_gstin,
        supplier_name=b.supplier_name or p.supplier_name,
        invoice_no=b.invoice_no,
        category="MATCHED",
        match_type=match_type,
        itc_books_paise=b.tax_total_paise,
        itc_portal_paise=p.tax_total_paise,
        itc_at_risk_paise=0,
        itc_claimable_paise=p.tax_total_paise,
        itc_unconfirmed_paise=0,
        claimable_igst_paise=p.igst_paise,
        claimable_cgst_paise=p.cgst_paise,
        claimable_sgst_paise=p.sgst_paise,
        claimable_cess_paise=p.cess_paise,
        recommended_ims_action="ACCEPT",
        details=details,
    )


def match_purchases_and_portal(
    *,
    period: str,
    books: Sequence[BookPurchase],
    portal: Sequence[PortalPurchase],
    basis: ReconBasis,
    tolerance_paise: int = 100,
    itc_policy: Mapping[str, str] | None = None,
) -> ReconMatchResult:
    """Match books purchases against portal records (IMS_LIVE or GSTR2B) purely."""
    del itc_policy  # Default P0 policy rules implemented directly per Section 8.2.3
    unmatched_books = list(books)
    unmatched_portal = list(portal)
    items: list[MatchedReconItem] = []

    # Pass 1: Exact (supplier_gstin, invoice_no_norm) one-to-one
    portal_by_key: dict[tuple[str, str], int] = {}
    for idx, p in enumerate(unmatched_portal):
        key = (p.supplier_gstin, p.invoice_no_norm)
        if key not in portal_by_key:
            portal_by_key[key] = idx

    used_books_idx: set[int] = set()
    used_portal_idx: set[int] = set()
    for b_idx, b in enumerate(unmatched_books):
        key = (b.supplier_gstin, b.invoice_no_norm)
        p_idx = portal_by_key.get(key)
        if p_idx is not None and p_idx not in used_portal_idx:
            used_books_idx.add(b_idx)
            used_portal_idx.add(p_idx)
            items.append(
                _classify_pair(
                    period=period,
                    b=b,
                    p=unmatched_portal[p_idx],
                    match_type="EXACT",
                    tolerance_paise=tolerance_paise,
                )
            )

    # Pass 2: Fuzzy pass on remaining unmatched items (same supplier GSTIN)
    rem_books = [i for i in range(len(unmatched_books)) if i not in used_books_idx]
    for b_idx in rem_books:
        b = unmatched_books[b_idx]
        scored: list[tuple[float, int]] = []
        for p_idx in range(len(unmatched_portal)):
            if p_idx in used_portal_idx:
                continue
            ok, sc = _is_fuzzy_candidate(b, unmatched_portal[p_idx])
            if ok:
                scored.append((sc, p_idx))
        if not scored:
            continue
        scored.sort(key=lambda x: x[0], reverse=True)
        # Tie on highest score -> ambiguous -> no match
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            continue
        best_score, best_p_idx = scored[0]
        used_books_idx.add(b_idx)
        used_portal_idx.add(best_p_idx)
        items.append(
            _classify_pair(
                period=period,
                b=b,
                p=unmatched_portal[best_p_idx],
                match_type="FUZZY",
                tolerance_paise=tolerance_paise,
                fuzzy_score=best_score,
            )
        )

    # Pass 3: GSTIN slip pass (unmatched only)
    for b_idx in range(len(unmatched_books)):
        if b_idx in used_books_idx:
            continue
        b = unmatched_books[b_idx]
        for p_idx in range(len(unmatched_portal)):
            if p_idx in used_portal_idx:
                continue
            p = unmatched_portal[p_idx]
            if (
                b.supplier_gstin != p.supplier_gstin
                and b.invoice_no_norm == p.invoice_no_norm
                and b.invoice_date == p.invoice_date
                and abs(b.taxable_paise - p.taxable_paise) <= 100
            ):
                used_books_idx.add(b_idx)
                used_portal_idx.add(p_idx)
                items.append(
                    MatchedReconItem(
                        case_key=f"{b.supplier_gstin}:{b.invoice_no_norm}:{period}",
                        invoice_id=b.id,
                        portal_record_id=p.id,
                        supplier_gstin=b.supplier_gstin,
                        supplier_name=b.supplier_name or p.supplier_name,
                        invoice_no=b.invoice_no,
                        category="GSTIN_MISMATCH",
                        match_type="NONE",
                        itc_books_paise=b.tax_total_paise,
                        itc_portal_paise=p.tax_total_paise,
                        itc_at_risk_paise=b.tax_total_paise,
                        itc_claimable_paise=0,
                        itc_unconfirmed_paise=0,
                        claimable_igst_paise=0,
                        claimable_cgst_paise=0,
                        claimable_sgst_paise=0,
                        claimable_cess_paise=0,
                        recommended_ims_action="PENDING",
                        details={
                            "gstin_slip": True,
                            "portal_supplier_gstin": p.supplier_gstin,
                        },
                    )
                )
                break

    # Remaining unmatched books invoices
    missing_cat: ReconCategory = "NOT_YET_UPLOADED" if basis == "IMS_LIVE" else "MISSING_IN_2B"
    for b_idx, b in enumerate(unmatched_books):
        if b_idx in used_books_idx:
            continue
        items.append(
            MatchedReconItem(
                case_key=f"{b.supplier_gstin}:{b.invoice_no_norm}:{period}",
                invoice_id=b.id,
                portal_record_id=None,
                supplier_gstin=b.supplier_gstin,
                supplier_name=b.supplier_name,
                invoice_no=b.invoice_no,
                category=missing_cat,
                match_type="NONE",
                itc_books_paise=b.tax_total_paise,
                itc_portal_paise=0,
                itc_at_risk_paise=b.tax_total_paise,
                itc_claimable_paise=0,
                itc_unconfirmed_paise=0,
                claimable_igst_paise=0,
                claimable_cgst_paise=0,
                claimable_sgst_paise=0,
                claimable_cess_paise=0,
                recommended_ims_action=None,
                details={
                    "invoice_date": b.invoice_date.isoformat(),
                    "taxable_paise": b.taxable_paise,
                },
            )
        )

    # Remaining unmatched portal records -> MISSING_IN_BOOKS
    for p_idx, p in enumerate(unmatched_portal):
        if p_idx in used_portal_idx:
            continue
        items.append(
            MatchedReconItem(
                case_key=f"{p.supplier_gstin}:{p.invoice_no_norm}:{period}",
                invoice_id=None,
                portal_record_id=p.id,
                supplier_gstin=p.supplier_gstin,
                supplier_name=p.supplier_name,
                invoice_no=p.invoice_no,
                category="MISSING_IN_BOOKS",
                match_type="NONE",
                itc_books_paise=0,
                itc_portal_paise=p.tax_total_paise,
                itc_at_risk_paise=0,
                itc_claimable_paise=0,
                itc_unconfirmed_paise=p.tax_total_paise,
                claimable_igst_paise=0,
                claimable_cgst_paise=0,
                claimable_sgst_paise=0,
                claimable_cess_paise=0,
                recommended_ims_action="PENDING",
                details={
                    "invoice_date": p.invoice_date.isoformat(),
                    "taxable_paise": p.taxable_paise,
                },
            )
        )

    counts: dict[str, int] = {}
    risk_by_cat: dict[str, int] = {}
    total_risk = 0
    total_unconf = 0
    c_igst = c_cgst = c_sgst = c_cess = 0

    for item in items:
        counts[item.category] = counts.get(item.category, 0) + 1
        risk_by_cat[item.category] = risk_by_cat.get(item.category, 0) + item.itc_at_risk_paise
        total_risk += item.itc_at_risk_paise
        total_unconf += item.itc_unconfirmed_paise
        c_igst += item.claimable_igst_paise
        c_cgst += item.claimable_cgst_paise
        c_sgst += item.claimable_sgst_paise
        c_cess += item.claimable_cess_paise

    p2b_igst = sum(p.igst_paise for p in portal if p.itc_available and p.ims_action != "REJECTED")
    p2b_cgst = sum(p.cgst_paise for p in portal if p.itc_available and p.ims_action != "REJECTED")
    p2b_sgst = sum(p.sgst_paise for p in portal if p.itc_available and p.ims_action != "REJECTED")
    p2b_cess = sum(p.cess_paise for p in portal if p.itc_available and p.ims_action != "REJECTED")

    return ReconMatchResult(
        items=tuple(items),
        counts_by_category=counts,
        at_risk_by_category=risk_by_cat,
        total_at_risk_paise=total_risk,
        total_unconfirmed_paise=total_unconf,
        claimable_igst_paise=c_igst,
        claimable_cgst_paise=c_cgst,
        claimable_sgst_paise=c_sgst,
        claimable_cess_paise=c_cess,
        portal_2b_igst_paise=p2b_igst,
        portal_2b_cgst_paise=p2b_cgst,
        portal_2b_sgst_paise=p2b_sgst,
        portal_2b_cess_paise=p2b_cess,
    )
