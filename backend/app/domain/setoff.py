"""Rule 88A / Section 49 optimal ITC set-off engine (Section 8.5.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

TaxHead = Literal["IGST", "CGST", "SGST", "CESS"]


@dataclass(frozen=True)
class TaxLedger:
    """Tax amounts by GST head in integer paise."""

    igst: int = 0
    cgst: int = 0
    sgst: int = 0
    cess: int = 0

    def __post_init__(self) -> None:
        if min(self.igst, self.cgst, self.sgst, self.cess) < 0:
            raise ValueError("TaxLedger values must be non-negative")


@dataclass(frozen=True)
class SetoffStep:
    """One utilization step in the Rule 88A set-off trace."""

    credit_head: TaxHead
    liability_head: TaxHead
    amount_paise: int


@dataclass(frozen=True)
class SetoffResult:
    """Complete Rule 88A set-off utilization and remaining cash payable."""

    liability: TaxLedger
    credit_available: TaxLedger
    credit_used_by_pair: dict[tuple[TaxHead, TaxHead], int]
    cash_payable: TaxLedger
    credit_remaining: TaxLedger
    steps: tuple[SetoffStep, ...]

    @property
    def total_cash_payable(self) -> int:
        return (
            self.cash_payable.igst
            + self.cash_payable.cgst
            + self.cash_payable.sgst
            + self.cash_payable.cess
        )

    @property
    def total_itc_used(self) -> int:
        return sum(self.credit_used_by_pair.values())


def compute_rule88a_setoff(liability: TaxLedger, credit: TaxLedger) -> SetoffResult:
    """Compute cash-minimizing GST ITC utilization strictly following Rule 88A."""
    rem_liab: dict[TaxHead, int] = {
        "IGST": liability.igst,
        "CGST": liability.cgst,
        "SGST": liability.sgst,
        "CESS": liability.cess,
    }
    rem_cred: dict[TaxHead, int] = {
        "IGST": credit.igst,
        "CGST": credit.cgst,
        "SGST": credit.sgst,
        "CESS": credit.cess,
    }
    steps: list[SetoffStep] = []
    by_pair: dict[tuple[TaxHead, TaxHead], int] = {}

    def apply(c_head: TaxHead, l_head: TaxHead, cap: int | None = None) -> None:
        avail = rem_cred[c_head]
        due = rem_liab[l_head]
        limit = due if cap is None else min(due, cap)
        amt = min(avail, limit)
        if amt <= 0:
            return
        rem_cred[c_head] -= amt
        rem_liab[l_head] -= amt
        by_pair[(c_head, l_head)] = by_pair.get((c_head, l_head), 0) + amt
        steps.append(SetoffStep(credit_head=c_head, liability_head=l_head, amount_paise=amt))

    # 1. IGST credit -> IGST liability
    apply("IGST", "IGST")

    # 2. Shortfall-first allocation of remaining IGST credit to CGST and SGST
    sc = max(0, rem_liab["CGST"] - rem_cred["CGST"])
    ss = max(0, rem_liab["SGST"] - rem_cred["SGST"])
    apply("IGST", "CGST", cap=sc)
    apply("IGST", "SGST", cap=ss)

    # 3. Still-remaining IGST credit -> remaining CGST then SGST liability
    apply("IGST", "CGST")
    apply("IGST", "SGST")

    # 4. CGST credit -> CGST then IGST
    apply("CGST", "CGST")
    apply("CGST", "IGST")

    # 5. SGST credit -> SGST then IGST
    apply("SGST", "SGST")
    apply("SGST", "IGST")

    # 6. Cess credit -> Cess only
    apply("CESS", "CESS")

    return SetoffResult(
        liability=liability,
        credit_available=credit,
        credit_used_by_pair=by_pair,
        cash_payable=TaxLedger(
            igst=rem_liab["IGST"],
            cgst=rem_liab["CGST"],
            sgst=rem_liab["SGST"],
            cess=rem_liab["CESS"],
        ),
        credit_remaining=TaxLedger(
            igst=rem_cred["IGST"],
            cgst=rem_cred["CGST"],
            sgst=rem_cred["SGST"],
            cess=rem_cred["CESS"],
        ),
        steps=tuple(steps),
    )
