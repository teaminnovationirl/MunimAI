"""Half-up integer GST line tax arithmetic (INV-06: zero floats)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TaxSplit:
    """Computed GST components in integer paise."""

    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int

    @property
    def total_tax_paise(self) -> int:
        return self.cgst_paise + self.sgst_paise + self.igst_paise + self.cess_paise


def compute_igst(taxable_paise: int, rate_bp: int) -> int:
    """Compute inter-state IGST in paise with half-up integer arithmetic."""
    if taxable_paise < 0 or rate_bp < 0:
        raise ValueError("taxable_paise and rate_bp must be non-negative")
    return (taxable_paise * rate_bp + 5000) // 10000


def compute_cgst_sgst(taxable_paise: int, rate_bp: int) -> tuple[int, int]:
    """Compute intra-state CGST and SGST in paise (each at half rate, half-up)."""
    if taxable_paise < 0 or rate_bp < 0:
        raise ValueError("taxable_paise and rate_bp must be non-negative")
    half = (taxable_paise * rate_bp + 10000) // 20000
    return half, half


def compute_line_tax(
    taxable_paise: int,
    rate_bp: int,
    supply_type: Literal["INTRA", "INTER"],
    cess_bp: int = 0,
) -> TaxSplit:
    """Compute CGST/SGST/IGST/Cess in integer paise for a line."""
    cess = compute_igst(taxable_paise, cess_bp) if cess_bp > 0 else 0
    if supply_type == "INTER":
        return TaxSplit(
            cgst_paise=0,
            sgst_paise=0,
            igst_paise=compute_igst(taxable_paise, rate_bp),
            cess_paise=cess,
        )
    cgst, sgst = compute_cgst_sgst(taxable_paise, rate_bp)
    return TaxSplit(cgst_paise=cgst, sgst_paise=sgst, igst_paise=0, cess_paise=cess)


def determine_supply_type(supplier_state: str, pos_state: str) -> Literal["INTRA", "INTER"]:
    """Return INTRA when supplier state equals place of supply, else INTER."""
    return "INTRA" if supplier_state == pos_state else "INTER"
