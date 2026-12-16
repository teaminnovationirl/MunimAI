"""Unit tests for Phase 1: i18n catalog validation, INV-01 number postcheck, and INV-04 guard."""

from __future__ import annotations

from app.core.security import detect_and_redact_credentials
from app.i18n.catalog import render_message, validate_catalogs
from app.llm.postcheck import normalise_digits_and_commas, verify_llm_numbers


def test_i18n_catalog_parity_and_button_length() -> None:
    errors = validate_catalogs()
    assert errors == []
    assert "Got it" in render_message("capture.received", "en")
    assert "ಸರಿ" in render_message("capture.received", "kn")
    assert "मिल गया" in render_message("capture.received", "hi")


def test_inv01_number_postcheck_handles_kannada_devanagari_and_commas() -> None:
    facts = {
        "owner_business": "Kittur Cement and Hardware",
        "owner_gstin": "29ZZKPK4821M1Z5",
        "supplier_name": "Tungabhadra Steel",
        "invoices": [
            {
                "invoice_no": "TS/2627/0457",
                "date": "05 Nov 2026",
                "total": "₹1,41,600",
                "tax": "₹21,600",
            }
        ],
        "deadline": "11 Dec 2026",
    }

    ok, bad = verify_llm_numbers(
        "Namaste Tungabhadra Steel. Invoice TS/2627/0457 dated 05 Nov 2026 for ₹1,41,600 (GST ₹21,600) due 11 Dec 2026.",
        facts,
    )
    assert ok is True
    assert bad == []

    # Kannada digits for 1,41,600 and 21,600
    assert normalise_digits_and_commas("₹೧,೪೧,೬೦೦") == "₹141600"
    ok_kn, bad_kn = verify_llm_numbers(
        "ಇನ್‌ವಾಯ್ಸ್ TS/2627/0457 ಮೊತ್ತ ₹೧,೪೧,೬೦೦ (GST ₹೨೧,೬೦೦).",
        facts,
    )
    assert ok_kn is True
    assert bad_kn == []

    # Hallucinated penalty amount fails postcheck
    ok_bad, unexpected = verify_llm_numbers(
        "Please upload TS/2627/0457 for ₹1,41,600 or pay penalty ₹5,000.",
        facts,
    )
    assert ok_bad is False
    assert "5000" in unexpected


def test_inv04_credential_detection() -> None:
    redacted, flagged = detect_and_redact_credentials("My GST portal OTP 482913 please check")
    assert flagged is True
    assert redacted == "[REDACTED]"

    redacted2, flagged2 = detect_and_redact_credentials("password is mysecretpass")
    assert flagged2 is True
    assert redacted2 == "[REDACTED]"

    clean, flagged3 = detect_and_redact_credentials("Sending cement lorry KA25AB1234 to Belagavi")
    assert flagged3 is False
    assert clean == "Sending cement lorry KA25AB1234 to Belagavi"
