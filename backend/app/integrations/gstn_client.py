"""HTTP client for simulated GSTN sandbox endpoints (INV-03)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx

from app.core.config import get_settings
from app.domain.invoice_no import normalise_invoice_no
from app.domain.periods import Period
from app.integrations._transport import normalize_sync_transport


@dataclass(frozen=True)
class SandboxPortalRecord:
    """Normalized supplier record returned from sandbox IMS or GSTR-2B."""

    supplier_gstin: str
    supplier_name: str
    invoice_no: str
    invoice_no_norm: str
    invoice_date: date
    doc_type: str
    place_of_supply: str
    reverse_charge: bool
    taxable_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int
    total_paise: int
    itc_available: bool
    itc_unavailable_reason: str | None
    ims_action: str
    uploaded_at: datetime | None


@dataclass(frozen=True)
class Gstr2bFetchResult:
    """Parsed GSTR-2B response or unavailable indicator."""

    available: bool
    available_from: date | None
    generated_on: date | None
    raw_payload: dict[str, Any] | None
    records: list[SandboxPortalRecord]


def _parse_gstn_date(s: str) -> date:
    day, mon, yr = s.split("-")
    return date(int(yr), int(mon), int(day))


class GstnClient:
    """HTTP-only client communicating with SANDBOX_BASE_URL (INV-03)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        admin_token: str | None = None,
        transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.sandbox_base_url).rstrip("/")
        self._api_key = api_key or settings.sandbox_api_key
        self._admin_token = admin_token or settings.demo_admin_token
        self._transport = normalize_sync_transport(transport)
        self._timeout_s = timeout_s

    def _client(self) -> httpx.Client:
        headers = {"X-Sandbox-Key": self._api_key}
        return httpx.Client(
            base_url=self._base_url,
            headers=headers,
            transport=self._transport,
            timeout=self._timeout_s,
        )

    def fetch_ims(self, gstin: str, period: str) -> list[SandboxPortalRecord]:
        """GET /gstn/v1/ims and map to SandboxPortalRecord list."""
        with self._client() as client:
            resp = client.get("/gstn/v1/ims", params={"gstin": gstin, "period": period})
            resp.raise_for_status()
            data = resp.json()

        out: list[SandboxPortalRecord] = []
        for r in data.get("records", []):
            out.append(
                SandboxPortalRecord(
                    supplier_gstin=r["supplier_gstin"],
                    supplier_name=r["supplier_name"],
                    invoice_no=r["invoice_no"],
                    invoice_no_norm=r.get("invoice_no_norm")
                    or normalise_invoice_no(r["invoice_no"]),
                    invoice_date=date.fromisoformat(r["invoice_date"]),
                    doc_type=r.get("doc_type", "B2B"),
                    place_of_supply=r["pos"],
                    reverse_charge=bool(r.get("reverse_charge", False)),
                    taxable_paise=int(r["taxable"]),
                    igst_paise=int(r["igst"]),
                    cgst_paise=int(r["cgst"]),
                    sgst_paise=int(r["sgst"]),
                    cess_paise=int(r.get("cess", 0)),
                    total_paise=int(r["total"]),
                    itc_available=bool(r.get("itc_available", True)),
                    itc_unavailable_reason=r.get("itc_unavailable_reason"),
                    ims_action=r.get("ims_action", "NO_ACTION"),
                    uploaded_at=datetime.fromisoformat(r["uploaded_at"])
                    if r.get("uploaded_at")
                    else None,
                )
            )
        return out

    def fetch_gstr2b(self, gstin: str, period: str) -> Gstr2bFetchResult:
        """GET /gstn/v1/gstr2b and map Section 10.4 JSON to records."""
        with self._client() as client:
            resp = client.get("/gstn/v1/gstr2b", params={"gstin": gstin, "period": period})
            if resp.status_code == 404:
                body = resp.json()
                detail = body.get("detail", body)
                avail_str = detail.get("available_from") if isinstance(detail, dict) else None
                return Gstr2bFetchResult(
                    available=False,
                    available_from=date.fromisoformat(avail_str) if avail_str else None,
                    generated_on=None,
                    raw_payload=None,
                    records=[],
                )
            resp.raise_for_status()
            raw = resp.json()

        data = raw.get("data", {})
        gendt = (
            _parse_gstn_date(data["gendt"])
            if data.get("gendt")
            else Period.parse(period).end_date()
        )
        records: list[SandboxPortalRecord] = []
        for sup in data.get("docdata", {}).get("b2b", []):
            ctin = sup["ctin"]
            trdnm = sup["trdnm"]
            for inv in sup.get("inv", []):
                records.append(
                    SandboxPortalRecord(
                        supplier_gstin=ctin,
                        supplier_name=trdnm,
                        invoice_no=inv["inum"],
                        invoice_no_norm=normalise_invoice_no(inv["inum"]),
                        invoice_date=_parse_gstn_date(inv["dt"]),
                        doc_type=inv.get("typ", "B2B"),
                        place_of_supply=inv["pos"],
                        reverse_charge=(inv.get("rev", "N") == "Y"),
                        taxable_paise=int(inv["txval"]),
                        igst_paise=int(inv["igst"]),
                        cgst_paise=int(inv["cgst"]),
                        sgst_paise=int(inv["sgst"]),
                        cess_paise=int(inv.get("cess", 0)),
                        total_paise=int(inv["val"]),
                        itc_available=(inv.get("itcavl", "Y") == "Y"),
                        itc_unavailable_reason=inv.get("rsn") or None,
                        ims_action=inv.get("ims_action", "NO_ACTION"),
                        uploaded_at=datetime.fromisoformat(inv["uploaded_at"])
                        if inv.get("uploaded_at")
                        else None,
                    )
                )
        return Gstr2bFetchResult(
            available=True,
            available_from=None,
            generated_on=gendt,
            raw_payload=raw,
            records=records,
        )

    def file_return(
        self,
        *,
        gstin: str,
        return_type: str,
        period: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        """POST /gstn/v1/returns/{type}/file with Idempotency-Key."""
        rtype = return_type.lower()
        with self._client() as client:
            resp = client.post(
                f"/gstn/v1/returns/{rtype}/file",
                json={"gstin": gstin, "period": period, "payload": payload},
                headers={"Idempotency-Key": idempotency_key},
            )
            resp.raise_for_status()
            return dict(resp.json())

    def get_return_status(self, *, gstin: str, period: str) -> dict[str, Any]:
        """GET /gstn/v1/returns/status."""
        with self._client() as client:
            resp = client.get("/gstn/v1/returns/status", params={"gstin": gstin, "period": period})
            resp.raise_for_status()
            return dict(resp.json())

    def admin_reset(self) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                "/admin/reset",
                headers={"X-Demo-Admin-Token": self._admin_token},
            )
            resp.raise_for_status()
            return dict(resp.json())

    def admin_supplier_upload(
        self,
        *,
        recipient_gstin: str,
        supplier_gstin: str,
        invoice_no: str,
        period: str,
    ) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                "/admin/supplier-upload",
                json={
                    "recipient_gstin": recipient_gstin,
                    "supplier_gstin": supplier_gstin,
                    "invoice_no": invoice_no,
                    "period": period,
                },
                headers={"X-Demo-Admin-Token": self._admin_token},
            )
            resp.raise_for_status()
            return dict(resp.json())

    def admin_generate_2b(self, *, gstin: str, period: str) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                "/admin/generate-2b",
                json={"gstin": gstin, "period": period},
                headers={"X-Demo-Admin-Token": self._admin_token},
            )
            resp.raise_for_status()
            return dict(resp.json())
