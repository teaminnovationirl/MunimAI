"""Media upload sanitization (magic bytes, pixel limit, EXIF stripping, PDF rendering) and quality gate."""

from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import imagehash
import numpy as np
import pypdfium2 as pdfium
from fastapi import status
from PIL import Image, ImageOps

from app.core.config import get_settings
from app.core.errors import ProblemDetailError
from app.core.ids import sha256_bytes

MAX_IMAGE_PIXELS = 40_000_000
MAX_PDF_PAGES = 5
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class SanitizedMedia:
    data: bytes
    mime: str
    sha256: str
    size_bytes: int
    width: int | None
    height: int | None
    phash: str | None


@dataclass(frozen=True)
class QualityVerdict:
    verdict: str  # "PASS" | "FAIL"
    reasons: list[str]
    blur_var: float
    width: int
    height: int
    mean_brightness: float

    def to_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict,
            "reasons": self.reasons,
            "blur_var": round(self.blur_var, 2),
            "width": self.width,
            "height": self.height,
            "mean_brightness": round(self.mean_brightness, 2),
        }


def sniff_mime(data: bytes) -> str | None:
    """Detect supported image/PDF/audio MIME types purely from magic bytes."""
    if len(data) < 4:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and len(data) >= 12:
        if data[8:12] == b"WEBP":
            return "image/webp"
        if data[8:12] == b"WAVE":
            return "audio/wav"
    if data[:4] == b"%PDF":
        return "application/pdf"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "audio/webm"
    if data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    return None


def sanitize_bill_upload(raw_bytes: bytes) -> SanitizedMedia:
    """Validate size and magic bytes, strip EXIF via JPEG re-encoding, and cap pixels/pages."""
    settings = get_settings()
    if len(raw_bytes) > settings.upload_max_bytes:
        raise ProblemDetailError(
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            title="File too large",
            detail=f"Upload exceeds limit of {settings.upload_max_bytes} bytes.",
            code="UPLOAD_TOO_LARGE",
        )
    mime = sniff_mime(raw_bytes)
    if mime not in ("image/jpeg", "image/png", "image/webp", "application/pdf"):
        raise ProblemDetailError(
            status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            title="Unsupported media type",
            detail="Only JPEG, PNG, WebP, or PDF bill documents are accepted.",
            code="UNSUPPORTED_MEDIA_TYPE",
        )

    if mime == "application/pdf":
        doc = pdfium.PdfDocument(raw_bytes)
        try:
            if len(doc) > MAX_PDF_PAGES:
                raise ProblemDetailError(
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    title="PDF exceeds page limit",
                    detail=f"PDFs may have at most {MAX_PDF_PAGES} pages.",
                    code="PDF_TOO_MANY_PAGES",
                )
        finally:
            doc.close()
        return SanitizedMedia(
            data=raw_bytes,
            mime="application/pdf",
            sha256=sha256_bytes(raw_bytes),
            size_bytes=len(raw_bytes),
            width=None,
            height=None,
            phash=None,
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.verify()
        with Image.open(io.BytesIO(raw_bytes)) as im2:
            w, h = im2.size
            if w * h > MAX_IMAGE_PIXELS:
                raise ProblemDetailError(
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    title="Image too large",
                    detail="Image pixel count exceeds 40 megapixels.",
                    code="IMAGE_PIXELS_EXCEEDED",
                )
            transposed = ImageOps.exif_transpose(im2)
            rgb = transposed.convert("RGB")
            phash_hex = str(imagehash.phash(rgb))[:16]
            out_buf = io.BytesIO()
            rgb.save(out_buf, format="JPEG", quality=90, optimize=True)
            clean_bytes = out_buf.getvalue()
            clean_w, clean_h = rgb.size
    except ProblemDetailError:
        raise
    except Exception as exc:
        raise ProblemDetailError(
            status=status.HTTP_400_BAD_REQUEST,
            title="Corrupt image",
            detail="Could not decode uploaded image.",
            code="CORRUPT_IMAGE",
        ) from exc

    return SanitizedMedia(
        data=clean_bytes,
        mime="image/jpeg",
        sha256=sha256_bytes(clean_bytes),
        size_bytes=len(clean_bytes),
        width=clean_w,
        height=clean_h,
        phash=phash_hex,
    )


def render_pdf_pages_to_jpeg(pdf_bytes: bytes, dpi: int = 200) -> list[bytes]:
    """Render up to MAX_PDF_PAGES PDF pages into JPEG bytes."""
    doc = pdfium.PdfDocument(pdf_bytes)
    pages: list[bytes] = []
    try:
        scale = max(1, round(dpi / 72.0))
        for idx in range(min(len(doc), MAX_PDF_PAGES)):
            page = doc[idx]
            bitmap = page.render(scale=scale)
            pil_img = bitmap.to_pil().convert("RGB")
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=90, optimize=True)
            pages.append(buf.getvalue())
    finally:
        doc.close()
    return pages


def downscale_image_max_side(img_bytes: bytes, max_side: int = 1600) -> bytes:
    """Downscale image so its longest side is at most ``max_side`` px (Section 12.6)."""
    with Image.open(io.BytesIO(img_bytes)) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if max(w, h) <= max_side:
            return img_bytes
        ratio = max_side / float(max(w, h))
        resized = rgb.resize(
            (max(1, int(w * ratio)), max(1, int(h * ratio))), Image.Resampling.LANCZOS
        )
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=88, optimize=True)
        return buf.getvalue()


def evaluate_image_quality(img_bytes: bytes, blur_min: float | None = None) -> QualityVerdict:
    """Evaluate bill photo quality gate (size, blur via Laplacian variance, brightness)."""
    threshold = blur_min if blur_min is not None else get_settings().quality_blur_min
    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        return QualityVerdict(
            verdict="FAIL",
            reasons=["TOO_SMALL"],
            blur_var=0.0,
            width=0,
            height=0,
            mean_brightness=0.0,
        )

    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mean_brightness = float(np.mean(gray))

    long_side = max(w, h)
    if long_side != 1600 and long_side > 0:
        scale = 1600.0 / float(long_side)
        gray_scaled = cv2.resize(
            gray,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        gray_scaled = gray

    blur_var = float(cv2.Laplacian(gray_scaled, cv2.CV_64F).var())
    reasons: list[str] = []
    if min(w, h) < 600:
        reasons.append("TOO_SMALL")
    if blur_var < threshold:
        reasons.append("BLURRY")
    if mean_brightness < 50.0:
        reasons.append("TOO_DARK")
    elif mean_brightness > 235.0:
        reasons.append("OVEREXPOSED")

    return QualityVerdict(
        verdict="PASS" if not reasons else "FAIL",
        reasons=reasons,
        blur_var=blur_var,
        width=w,
        height=h,
        mean_brightness=mean_brightness,
    )
