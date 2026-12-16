"""Unit and Hypothesis brute-force optimality tests for app.domain.setoff (Rule 88A)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.setoff import TaxLedger, compute_rule88a_setoff


def test_demo_month_end_setoff_numbers() -> None:
    # Section 16.3: liability IGST 7200, CGST 35010, SGST 35010; ITC IGST 5400, CGST 26405, SGST 26405
    liability = TaxLedger(igst=720000, cgst=3501000, sgst=3501000)
    credit = TaxLedger(igst=540000, cgst=2640500, sgst=2640500)
    res = compute_rule88a_setoff(liability, credit)
    assert res.cash_payable == TaxLedger(igst=180000, cgst=860500, sgst=860500)
    assert res.total_cash_payable == 1901000

    # Counterfactual without P2 (21600 tax = 10800 CGST + 10800 SGST)
    credit_no_p2 = TaxLedger(igst=540000, cgst=1560500, sgst=1560500)
    res_no_p2 = compute_rule88a_setoff(liability, credit_no_p2)
    assert res_no_p2.cash_payable == TaxLedger(igst=180000, cgst=1940500, sgst=1940500)
    assert res_no_p2.total_cash_payable == 4061000


def test_rule88a_counterexample_beats_naive_cgst_first() -> None:
    # Liability: (0, 100, 100), Credit: (100, 100, 0) -> cash MUST be 0
    res = compute_rule88a_setoff(
        TaxLedger(igst=0, cgst=100, sgst=100),
        TaxLedger(igst=100, cgst=100, sgst=0),
    )
    assert res.cash_payable == TaxLedger(igst=0, cgst=0, sgst=0)
    assert res.total_cash_payable == 0


def _bruteforce_min_cash(liab: TaxLedger, cred: TaxLedger) -> int:
    """Exhaustively compute the minimum cash over all legal Rule 88A / Sec 49 allocations."""
    best = liab.igst + liab.cgst + liab.sgst
    # Enumerate IGST->IGST (mandatory first step per Sec 49(5)(a)/Rule 88A)
    i_to_i = min(cred.igst, liab.igst)
    rem_igst_cred = cred.igst - i_to_i
    rem_igst_liab = liab.igst - i_to_i

    for i_to_c in range(min(rem_igst_cred, liab.cgst) + 1):
        i_to_s = min(rem_igst_cred - i_to_c, liab.sgst)
        # Remaining IGST credit cannot stay unused if any CGST/SGST liability remains
        if (rem_igst_cred - i_to_c - i_to_s) > 0 and (
            liab.cgst - i_to_c > 0 or liab.sgst - i_to_s > 0
        ):
            continue
        c_left_liab = liab.cgst - i_to_c
        s_left_liab = liab.sgst - i_to_s
        c_to_c = min(cred.cgst, c_left_liab)
        s_to_s = min(cred.sgst, s_left_liab)
        c_to_i = min(cred.cgst - c_to_c, rem_igst_liab)
        s_to_i = min(cred.sgst - s_to_s, rem_igst_liab - c_to_i)
        cash = (rem_igst_liab - c_to_i - s_to_i) + (c_left_liab - c_to_c) + (s_left_liab - s_to_s)
        if cash < best:
            best = cash
    return best


@given(
    li=st.integers(0, 6),
    lc=st.integers(0, 6),
    ls=st.integers(0, 6),
    ci=st.integers(0, 6),
    cc=st.integers(0, 6),
    cs=st.integers(0, 6),
)
@settings(max_examples=300)
def test_rule88a_bruteforce_optimality_property(
    li: int,
    lc: int,
    ls: int,
    ci: int,
    cc: int,
    cs: int,
) -> None:
    liab = TaxLedger(igst=li, cgst=lc, sgst=ls)
    cred = TaxLedger(igst=ci, cgst=cc, sgst=cs)
    res = compute_rule88a_setoff(liab, cred)

    assert res.cash_payable.igst >= 0
    assert res.cash_payable.cgst >= 0
    assert res.cash_payable.sgst >= 0
    assert res.credit_used_by_pair.get(("CGST", "SGST"), 0) == 0
    assert res.credit_used_by_pair.get(("SGST", "CGST"), 0) == 0

    igst_used = sum(v for (c, _), v in res.credit_used_by_pair.items() if c == "IGST")
    assert igst_used == min(cred.igst, li + lc + ls)
    assert res.total_cash_payable == _bruteforce_min_cash(liab, cred)
