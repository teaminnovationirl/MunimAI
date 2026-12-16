"""Generate synthetic Indian GST bill images & eval fixtures from demo_scenario.yaml."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import yaml
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from app.core.config import PROJECT_ROOT
from app.llm.schemas import (
    ConfidenceX,
    InvoiceExtraction,
    LineX,
    PartyX,
    TotalsX,
)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/seguisb.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/calibri.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _reencoded_jpeg_sha256(img_bytes: bytes) -> str:
    """Compute SHA-256 after the exact Pillow RGB JPEG normalization used by media upload."""
    with Image.open(io.BytesIO(img_bytes)) as im:
        rgb = im.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=90, optimize=True)
        return hashlib.sha256(buf.getvalue()).hexdigest()


def _render_invoice_image(
    *,
    layout: int,
    seller_name: str,
    seller_gstin: str,
    seller_city: str,
    buyer_name: str,
    buyer_gstin: str,
    buyer_city: str,
    invoice_no: str,
    invoice_date_printed: str,
    pos: str,
    tax_type: str,
    lines: list[dict[str, Any]],
    totals: dict[str, Any],
    degradation: str = "clean",
) -> bytes:
    w, h = 1200, 1650
    bg_color = (
        (225, 221, 214) if layout == 0 else ((220, 225, 232) if layout == 1 else (228, 228, 224))
    )
    img = Image.new("RGB", (w, h), color=bg_color)
    draw = ImageDraw.Draw(img)

    f_title = _load_font(38, bold=True)
    f_head = _load_font(26, bold=True)
    f_body = _load_font(22, bold=False)
    f_small = _load_font(19, bold=False)

    accent = (110, 26, 38) if layout == 0 else ((30, 58, 138) if layout == 1 else (31, 41, 55))
    draw.rectangle([40, 40, w - 40, h - 40], outline=accent, width=3)

    # Header bar
    if layout == 1:
        draw.rectangle([40, 40, w - 40, 140], fill=accent)
        draw.text((70, 68), "TAX INVOICE (SYNTHETIC DEMO)", fill=(255, 255, 255), font=f_title)
    else:
        draw.text((70, 65), "TAX INVOICE (SYNTHETIC DEMO)", fill=accent, font=f_title)
        draw.line([40, 135, w - 40, 135], fill=accent, width=2)

    # Seller & Buyer blocks
    y = 165
    draw.text((70, y), f"Supplier: {seller_name}", fill=(17, 24, 39), font=f_head)
    draw.text((70, y + 40), f"GSTIN: {seller_gstin}", fill=(17, 24, 39), font=f_body)
    draw.text(
        (70, y + 75),
        f"Address: {seller_city}, State {seller_gstin[:2]}",
        fill=(55, 65, 81),
        font=f_small,
    )

    draw.text((660, y), f"Invoice No: {invoice_no}", fill=(17, 24, 39), font=f_head)
    draw.text((660, y + 40), f"Date: {invoice_date_printed}", fill=(17, 24, 39), font=f_body)
    draw.text((660, y + 75), f"Place of Supply: {pos}", fill=(55, 65, 81), font=f_small)

    y = 305
    draw.rectangle([60, y, w - 60, y + 115], outline=(156, 163, 175), width=2)
    draw.text((80, y + 15), f"Billed To: {buyer_name}", fill=(17, 24, 39), font=f_head)
    draw.text((80, y + 52), f"Buyer GSTIN: {buyer_gstin}", fill=(17, 24, 39), font=f_body)
    draw.text((80, y + 82), f"City: {buyer_city}", fill=(55, 65, 81), font=f_small)

    # Line items header
    y = 460
    draw.rectangle([60, y, w - 60, y + 55], fill=(229, 231, 235), outline=(107, 114, 128), width=1)
    draw.text((75, y + 14), "Description", fill=(17, 24, 39), font=f_body)
    draw.text((460, y + 14), "HSN", fill=(17, 24, 39), font=f_body)
    draw.text((570, y + 14), "Qty", fill=(17, 24, 39), font=f_body)
    draw.text((710, y + 14), "Rate%", fill=(17, 24, 39), font=f_body)
    draw.text((830, y + 14), "Taxable", fill=(17, 24, 39), font=f_body)
    draw.text((1000, y + 14), "Tax", fill=(17, 24, 39), font=f_body)

    y += 65
    for line in lines:
        qty = float(line["qty"])
        price = float(line["price"])
        taxable = qty * price
        rate = float(line["rate"])
        tax_amt = taxable * rate / 100.0
        draw.text((75, y + 10), str(line["desc"])[:30], fill=(17, 24, 39), font=f_small)
        draw.text((460, y + 10), str(line["hsn"]), fill=(17, 24, 39), font=f_small)
        draw.text((570, y + 10), f"{line['qty']} {line['uqc']}", fill=(17, 24, 39), font=f_small)
        draw.text((710, y + 10), f"{line['rate']}%", fill=(17, 24, 39), font=f_small)
        draw.text((830, y + 10), f"{taxable:.2f}", fill=(17, 24, 39), font=f_small)
        draw.text((1000, y + 10), f"{tax_amt:.2f}", fill=(17, 24, 39), font=f_small)
        y += 55
        draw.line([60, y, w - 60, y], fill=(209, 213, 219), width=1)

    # Totals summary
    y = max(y + 60, 860)
    draw.rectangle([620, y, w - 60, y + 260], outline=accent, width=2)
    draw.text(
        (645, y + 20), f"Taxable Value: Rs. {totals['taxable']}", fill=(17, 24, 39), font=f_body
    )
    if tax_type == "CGST_SGST":
        draw.text((645, y + 60), f"CGST: Rs. {totals['cgst']}", fill=(17, 24, 39), font=f_body)
        draw.text((645, y + 100), f"SGST: Rs. {totals['sgst']}", fill=(17, 24, 39), font=f_body)
    else:
        draw.text((645, y + 60), f"IGST: Rs. {totals['igst']}", fill=(17, 24, 39), font=f_body)
        draw.text((645, y + 100), "CGST / SGST: Rs. 0.00", fill=(107, 114, 128), font=f_body)
    draw.line([635, y + 150, w - 75, y + 150], fill=accent, width=2)
    draw.text((645, y + 175), f"Grand Total: Rs. {totals['total']}", fill=accent, font=f_head)

    draw.text(
        (70, h - 105),
        "Synthetic Demo Invoice for MunimAI Prototype · Authorised Signatory",
        fill=(107, 114, 128),
        font=f_small,
    )

    if degradation == "blur_heavy":
        img = img.filter(ImageFilter.GaussianBlur(radius=16))
        img = ImageEnhance.Contrast(img).enhance(0.55)
    elif degradation == "skew":
        img = img.rotate(4, expand=False, fillcolor=bg_color)
    elif degradation == "low_light":
        img = ImageEnhance.Brightness(img).enhance(0.45)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, optimize=True)
    return buf.getvalue()


def _build_ground_truth(
    *,
    seller_name: str,
    seller_gstin: str,
    seller_city: str,
    buyer_name: str,
    buyer_gstin: str,
    buyer_city: str,
    invoice_no: str,
    invoice_date_iso: str,
    invoice_date_printed: str,
    pos: str,
    tax_type: str,
    lines: list[dict[str, Any]],
    totals: dict[str, Any],
) -> InvoiceExtraction:
    line_models: list[LineX] = []
    for ln in lines:
        qty_f = float(ln["qty"])
        price_f = float(ln["price"])
        taxable_val = qty_f * price_f
        rate_f = float(ln["rate"])
        tax_total = taxable_val * rate_f / 100.0
        if tax_type == "CGST_SGST":
            half = tax_total / 2.0
            cgst_s, sgst_s, igst_s = f"{half:.2f}", f"{half:.2f}", "0.00"
        else:
            cgst_s, sgst_s, igst_s = "0.00", "0.00", f"{tax_total:.2f}"
        line_models.append(
            LineX(
                description=str(ln["desc"]),
                hsn_sac=str(ln["hsn"]),
                qty=str(ln["qty"]),
                uqc_as_printed=str(ln["uqc"]),
                unit_price=str(ln["price"]),
                taxable_value=f"{taxable_val:.2f}",
                gst_rate_pct=str(ln["rate"]),
                cgst_amount=cgst_s,
                sgst_amount=sgst_s,
                igst_amount=igst_s,
                cess_amount="0.00",
            )
        )

    return InvoiceExtraction(
        doc_type="TAX_INVOICE",
        supplier=PartyX(
            name=seller_name,
            gstin=seller_gstin,
            state_as_printed=seller_gstin[:2],
            address=seller_city,
        ),
        buyer=PartyX(
            name=buyer_name,
            gstin=buyer_gstin,
            state_as_printed=buyer_gstin[:2],
            address=buyer_city,
        ),
        invoice_no=invoice_no,
        invoice_date_iso=invoice_date_iso,
        invoice_date_as_printed=invoice_date_printed,
        place_of_supply_as_printed=pos,
        reverse_charge=False,
        lines=line_models,
        totals=TotalsX(
            taxable_value=str(totals["taxable"]),
            cgst=str(totals["cgst"]),
            sgst=str(totals["sgst"]),
            igst=str(totals["igst"]),
            cess="0.00",
            round_off="0.00",
            grand_total=str(totals["total"]),
        ),
        confidence=ConfidenceX(
            supplier_gstin=0.98,
            buyer_gstin=0.98,
            invoice_no=0.98,
            invoice_date=0.98,
            taxable_value=0.98,
            tax_amounts=0.98,
            grand_total=0.99,
        ),
        image_issues=[],
        notes=None,
    )


def generate_all() -> dict[str, Any]:
    scenario = yaml.safe_load(
        (PROJECT_ROOT / "data/seeds/demo_scenario.yaml").read_text(encoding="utf-8")
    )
    kittur = scenario["businesses"]["BIZ_KITTUR"]
    parties = scenario["parties"]

    demo_dir = PROJECT_ROOT / "data/demo_media"
    eval_dir = PROJECT_ROOT / "data/eval"
    voice_dir = demo_dir / "voice"
    demo_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)
    voice_dir.mkdir(parents=True, exist_ok=True)

    mock_extractions: dict[str, dict[str, Any]] = {}
    samples_index: list[dict[str, Any]] = []
    eval_gt: dict[str, Any] = {}

    def _register_image(
        filename: str, img_bytes: bytes, gt: InvoiceExtraction, label: str, ref_id: str
    ) -> None:
        out_path = demo_dir / filename
        out_path.write_bytes(img_bytes)
        raw_sha = hashlib.sha256(img_bytes).hexdigest()
        norm_sha = _reencoded_jpeg_sha256(img_bytes)
        gt_dict = gt.model_dump(mode="json")
        mock_extractions[raw_sha] = gt_dict
        mock_extractions[norm_sha] = gt_dict
        samples_index.append(
            {
                "id": ref_id,
                "filename": filename,
                "label": label,
                "sha256": raw_sha,
            }
        )

    for idx, p in enumerate(scenario["purchases"]):
        sup = parties[p["supplier"]]
        inv_date_iso = str(p["date"])
        d_parts = inv_date_iso.split("-")
        inv_date_printed = f"{d_parts[2]}/{d_parts[1]}/{d_parts[0]}"
        gt = _build_ground_truth(
            seller_name=sup["name"],
            seller_gstin=sup["gstin"],
            seller_city=sup["city"],
            buyer_name=kittur["legal_name"],
            buyer_gstin=kittur["gstin"],
            buyer_city=kittur["city"],
            invoice_no=p["invoice_no"],
            invoice_date_iso=inv_date_iso,
            invoice_date_printed=inv_date_printed,
            pos=str(p["pos"]),
            tax_type=str(p["tax_type"]),
            lines=p["lines"],
            totals=p["totals"],
        )
        variants = p.get("images")
        if variants:
            for v_idx, v in enumerate(variants):
                var_name = str(v["variant"])
                fname = f"{p['id']}_{var_name}.jpg"
                img_bytes = _render_invoice_image(
                    layout=idx % 3,
                    seller_name=sup["name"],
                    seller_gstin=sup["gstin"],
                    seller_city=sup["city"],
                    buyer_name=kittur["legal_name"],
                    buyer_gstin=kittur["gstin"],
                    buyer_city=kittur["city"],
                    invoice_no=p["invoice_no"],
                    invoice_date_printed=inv_date_printed,
                    pos=str(p["pos"]),
                    tax_type=str(p["tax_type"]),
                    lines=p["lines"],
                    totals=p["totals"],
                    degradation=var_name,
                )
                _register_image(
                    fname,
                    img_bytes,
                    gt,
                    f"{p['id']} ({sup['name']} - {var_name})",
                    f"{p['id']}_{v_idx}",
                )
        else:
            fname = f"{p['id']}.jpg"
            img_bytes = _render_invoice_image(
                layout=idx % 3,
                seller_name=sup["name"],
                seller_gstin=sup["gstin"],
                seller_city=sup["city"],
                buyer_name=kittur["legal_name"],
                buyer_gstin=kittur["gstin"],
                buyer_city=kittur["city"],
                invoice_no=p["invoice_no"],
                invoice_date_printed=inv_date_printed,
                pos=str(p["pos"]),
                tax_type=str(p["tax_type"]),
                lines=p["lines"],
                totals=p["totals"],
            )
            _register_image(fname, img_bytes, gt, f"{p['id']} ({sup['name']})", p["id"])
            # Also save eval copy + skewed variant
            (eval_dir / fname).write_bytes(img_bytes)
            eval_gt[fname] = gt.model_dump(mode="json")

    for idx, s in enumerate(scenario["sales"]):
        if s.get("kind") == "B2C_SUMMARY":
            continue
        cust = parties[s["customer"]]
        inv_date_iso = str(s["date"])
        d_parts = inv_date_iso.split("-")
        inv_date_printed = f"{d_parts[2]}/{d_parts[1]}/{d_parts[0]}"
        gt = _build_ground_truth(
            seller_name=kittur["legal_name"],
            seller_gstin=kittur["gstin"],
            seller_city=kittur["city"],
            buyer_name=cust["name"],
            buyer_gstin=cust["gstin"],
            buyer_city=cust["city"],
            invoice_no=s["invoice_no"],
            invoice_date_iso=inv_date_iso,
            invoice_date_printed=inv_date_printed,
            pos=str(s["pos"]),
            tax_type=str(s["tax_type"]),
            lines=s["lines"],
            totals=s["totals"],
        )
        fname = f"{s['id']}.jpg"
        img_bytes = _render_invoice_image(
            layout=(idx + 1) % 3,
            seller_name=kittur["legal_name"],
            seller_gstin=kittur["gstin"],
            seller_city=kittur["city"],
            buyer_name=cust["name"],
            buyer_gstin=cust["gstin"],
            buyer_city=cust["city"],
            invoice_no=s["invoice_no"],
            invoice_date_printed=inv_date_printed,
            pos=str(s["pos"]),
            tax_type=str(s["tax_type"]),
            lines=s["lines"],
            totals=s["totals"],
        )
        _register_image(fname, img_bytes, gt, f"{s['id']} (Sale to {cust['name']})", s["id"])
        (eval_dir / fname).write_bytes(img_bytes)
        eval_gt[fname] = gt.model_dump(mode="json")

    # Also write eval blur & low_light calibration samples
    p1 = scenario["purchases"][0]
    sup1 = parties[p1["supplier"]]
    for deg in ("blur_heavy", "skew", "low_light"):
        b_bytes = _render_invoice_image(
            layout=0,
            seller_name=sup1["name"],
            seller_gstin=sup1["gstin"],
            seller_city=sup1["city"],
            buyer_name=kittur["legal_name"],
            buyer_gstin=kittur["gstin"],
            buyer_city=kittur["city"],
            invoice_no=p1["invoice_no"],
            invoice_date_printed="03/11/2026",
            pos="29",
            tax_type="CGST_SGST",
            lines=p1["lines"],
            totals=p1["totals"],
            degradation=deg,
        )
        (eval_dir / f"P1_{deg}.jpg").write_bytes(b_bytes)

    (demo_dir / "mock_extractions.json").write_text(
        json.dumps(mock_extractions, indent=2), encoding="utf-8"
    )
    (demo_dir / "samples.json").write_text(json.dumps(samples_index, indent=2), encoding="utf-8")
    (eval_dir / "ground_truth.json").write_text(json.dumps(eval_gt, indent=2), encoding="utf-8")

    # Voice sample placeholder transcript manifest
    (voice_dir / "manifest.json").write_text(
        json.dumps(
            {
                "default_kn": {
                    "lang": "kn",
                    "text": "ಬೆಳಗಾವಿ ಸಹ್ಯಾದ್ರಿ ಕನ್ಸ್ಟ್ರಕ್ಷನ್ಸ್ ಗೆ ಸಿಮೆಂಟ್ ಕಳುಹಿಸುತ್ತಿದ್ದೇನೆ, ಲಾರಿ KA25AB123",
                }
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return {"demo_images": len(samples_index), "eval_gt": len(eval_gt)}


def main() -> None:
    res = generate_all()
    print(res)


if __name__ == "__main__":
    main()
