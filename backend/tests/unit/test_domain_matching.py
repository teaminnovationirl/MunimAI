"""Table-driven unit tests for app.domain.matching (Section 8.2.2, 8.2.3, 16.3)."""

from __future__ import annotations

from datetime import date

from app.domain.invoice_no import normalise_invoice_no
from app.domain.matching import (
    BookPurchase,
    PortalPurchase,
    match_purchases_and_portal,
)


def _book(
    idx: str,
    gstin: str,
    inv_no: str,
    inv_date: date,
    taxable: int,
    igst: int = 0,
    cgst: int = 0,
    sgst: int = 0,
    pos: str = "29",
) -> BookPurchase:
    return BookPurchase(
        id=idx,
        supplier_gstin=gstin,
        supplier_name=f"Sup {idx}",
        invoice_no=inv_no,
        invoice_no_norm=normalise_invoice_no(inv_no),
        invoice_date=inv_date,
        place_of_supply=pos,
        taxable_paise=taxable,
        igst_paise=igst,
        cgst_paise=cgst,
        sgst_paise=sgst,
        cess_paise=0,
    )


def _portal(
    idx: str,
    gstin: str,
    inv_no: str,
    inv_date: date,
    taxable: int,
    igst: int = 0,
    cgst: int = 0,
    sgst: int = 0,
    pos: str = "29",
    itc_available: bool = True,
    ims_action: str = "NO_ACTION",
) -> PortalPurchase:
    return PortalPurchase(
        id=idx,
        supplier_gstin=gstin,
        supplier_name=f"Sup {idx}",
        invoice_no=inv_no,
        invoice_no_norm=normalise_invoice_no(inv_no),
        invoice_date=inv_date,
        place_of_supply=pos,
        taxable_paise=taxable,
        igst_paise=igst,
        cgst_paise=cgst,
        sgst_paise=sgst,
        cess_paise=0,
        itc_available=itc_available,
        ims_action=ims_action,
    )


def test_matching_section_16_3_gstr2b_exact_numbers() -> None:
    books = [
        _book(
            "P1",
            "29ZZMFM1001A1ZT",
            "MCD/26-27/1184",
            date(2026, 11, 3),
            6800000,
            cgst=612000,
            sgst=612000,
        ),
        _book(
            "P2",
            "29ZZTCT2002B1ZG",
            "TS/2627/0457",
            date(2026, 11, 5),
            12000000,
            cgst=1080000,
            sgst=1080000,
        ),
        _book(
            "P3",
            "29ZZDFD3003C1Z1",
            "DPD-2611-0093",
            date(2026, 11, 7),
            4500000,
            cgst=405000,
            sgst=405000,
        ),
        _book("P4", "27ZZKFK4004D1ZM", "KPF/MH/26/7781", date(2026, 11, 10), 3000000, igst=540000),
        _book("P5", "29ZZGPG5005E1Z0", "GHW/1123", date(2026, 11, 11), 2500000, igst=450000),
        _book(
            "P6",
            "29ZZMFM1001A1ZT",
            "MCD/26-27/1302",
            date(2026, 11, 12),
            3400000,
            cgst=476000,
            sgst=476000,
        ),
        _book(
            "P7",
            "29ZZSPS6006F1Z7",
            "SGE/26/0871",
            date(2026, 11, 14),
            1200000,
            cgst=108000,
            sgst=108000,
        ),
    ]
    portal_2b = [
        _portal(
            "PR1",
            "29ZZMFM1001A1ZT",
            "MCD/26-27/1184",
            date(2026, 11, 3),
            6800000,
            cgst=612000,
            sgst=612000,
        ),
        _portal(
            "PR2",
            "29ZZTCT2002B1ZG",
            "TS/2627/0457",
            date(2026, 11, 5),
            12000000,
            cgst=1080000,
            sgst=1080000,
        ),
        _portal(
            "PR3",
            "29ZZDFD3003C1Z1",
            "DPD-2611-0093",
            date(2026, 11, 7),
            4050000,
            cgst=364500,
            sgst=364500,
        ),
        _portal(
            "PR4", "27ZZKFK4004D1ZM", "KPF/MH/26/7781", date(2026, 11, 10), 3000000, igst=540000
        ),
        _portal("PR5", "29ZZGPG5005E1Z0", "GHW/1123", date(2026, 11, 11), 2500000, igst=450000),
        _portal(
            "PR6",
            "29ZZMFM1001A1ZT",
            "MCD/26-27/1302",
            date(2026, 11, 12),
            3400000,
            cgst=476000,
            sgst=476000,
        ),
        _portal(
            "PR7",
            "29ZZSPS6006F1Z7",
            "SGE/26/0871",
            date(2026, 11, 14),
            1200000,
            cgst=108000,
            sgst=108000,
        ),
        _portal(
            "PR8",
            "29ZZBFB7007G1ZL",
            "BWN/26-27/0318",
            date(2026, 11, 20),
            2200000,
            cgst=198000,
            sgst=198000,
        ),
    ]

    res = match_purchases_and_portal(
        period="2026-11", books=books, portal=portal_2b, basis="GSTR2B"
    )
    assert res.total_at_risk_paise == 531000
    assert res.total_unconfirmed_paise == 396000
    assert res.claimable_igst_paise == 540000
    assert res.claimable_cgst_paise == 2640500
    assert res.claimable_sgst_paise == 2640500
    assert res.total_claimable_paise == 5821000
    assert res.total_portal_2b_paise == 6667000

    by_inv = {i.invoice_no: i for i in res.items}
    assert by_inv["DPD-2611-0093"].category == "VALUE_MISMATCH"
    assert by_inv["DPD-2611-0093"].recommended_ims_action == "ACCEPT"
    assert by_inv["GHW/1123"].category == "TAX_HEAD_MISMATCH"
    assert by_inv["GHW/1123"].recommended_ims_action == "PENDING"
    assert by_inv["BWN/26-27/0318"].category == "MISSING_IN_BOOKS"
    assert by_inv["BWN/26-27/0318"].recommended_ims_action == "PENDING"


def test_matching_fuzzy_gstin_slip_and_unavailable_rejected() -> None:
    books = [
        _book(
            "B1",
            "29ZZMFM1001A1ZT",
            "INV-2026-0991",
            date(2026, 11, 5),
            100000,
            cgst=9000,
            sgst=9000,
        ),
        _book(
            "B2", "29ZZTCT2002B1ZG", "SLIP/100", date(2026, 11, 6), 200000, cgst=18000, sgst=18000
        ),
        _book(
            "B3", "29ZZSPS6006F1Z7", "UNAVAIL/1", date(2026, 11, 7), 100000, cgst=9000, sgst=9000
        ),
        _book("B4", "29ZZSPS6006F1Z7", "REJ/1", date(2026, 11, 8), 100000, cgst=9000, sgst=9000),
        _book("B5", "29ZZBFB7007G1ZL", "MISS2B/1", date(2026, 11, 9), 100000, cgst=9000, sgst=9000),
    ]
    portal = [
        # Fuzzy match: date +2 days, trailing digits 991 match + taxable within 100 paise
        _portal(
            "P1",
            "29ZZMFM1001A1ZT",
            "INV-2026X-0991",
            date(2026, 11, 7),
            100050,
            cgst=9000,
            sgst=9000,
        ),
        # GSTIN slip: same invoice_no_norm, same date, taxable within 100 paise, different GSTIN
        _portal(
            "P2", "29ZZTCT2002B1ZH", "SLIP-0100", date(2026, 11, 6), 200000, cgst=18000, sgst=18000
        ),
        _portal(
            "P3",
            "29ZZSPS6006F1Z7",
            "UNAVAIL/1",
            date(2026, 11, 7),
            100000,
            cgst=9000,
            sgst=9000,
            itc_available=False,
        ),
        _portal(
            "P4",
            "29ZZSPS6006F1Z7",
            "REJ/1",
            date(2026, 11, 8),
            100000,
            cgst=9000,
            sgst=9000,
            ims_action="REJECTED",
        ),
    ]
    res = match_purchases_and_portal(period="2026-11", books=books, portal=portal, basis="GSTR2B")
    by_inv = {i.invoice_no: i for i in res.items}
    assert by_inv["INV-2026-0991"].match_type == "FUZZY"
    assert by_inv["INV-2026-0991"].category == "MATCHED"
    assert by_inv["INV-2026-0991"].details["needs_confirmation"] is True
    assert by_inv["SLIP/100"].category == "GSTIN_MISMATCH"
    assert by_inv["UNAVAIL/1"].category == "ITC_UNAVAILABLE"
    assert by_inv["REJ/1"].category == "REJECTED_IN_IMS"
    assert by_inv["MISS2B/1"].category == "MISSING_IN_2B"
