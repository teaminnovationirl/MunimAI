"""Idempotent rules corpus extraction and chunking for PostgreSQL FTS retrieval."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.clock import clock
from app.core.config import PROJECT_ROOT
from app.core.logging import get_logger
from app.db.models.rules import RulesChunk, RulesDoc
from app.jobs.handlers import register_job

logger = get_logger(__name__)


def _devanagari_ratio(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    dev = sum(1 for ch in letters if "\u0900" <= ch <= "\u097f")
    return dev / len(letters)


def _extract_file_text(path: Path) -> list[tuple[int, str]]:
    """Extract (page_no, text) tuples from TXT/MD/PDF, skipping mostly-Devanagari PDF pages."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        pages: list[tuple[int, str]] = []
        pdf = pdfium.PdfDocument(str(path))
        try:
            for idx in range(len(pdf)):
                page = pdf[idx]
                txt_page = page.get_textpage()
                text = str(txt_page.get_text_range() or "")
                txt_page.close()
                page.close()
                if _devanagari_ratio(text) > 0.30:
                    continue
                norm = re.sub(r"[ \t]+", " ", text).strip()
                if norm:
                    pages.append((idx + 1, norm))
        finally:
            pdf.close()
        return pages

    raw = path.read_text(encoding="utf-8")
    norm = re.sub(r"\r\n?", "\n", raw).strip()
    return [(1, norm)] if norm else []


def chunk_pages(
    pages: list[tuple[int, str]],
    *,
    max_chars: int = 1600,
    overlap_chars: int = 200,
) -> list[tuple[str, int, int]]:
    """Split extracted pages into overlapping chunks with (text, page_from, page_to)."""
    chunks: list[tuple[str, int, int]] = []
    cur_text = ""
    cur_p_from = pages[0][0] if pages else 1
    cur_p_to = cur_p_from

    for page_no, page_txt in pages:
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", page_txt) if p.strip()]
        if not paragraphs:
            paragraphs = [page_txt.strip()]
        for para in paragraphs:
            if not cur_text:
                cur_p_from = page_no
                cur_text = para
                cur_p_to = page_no
            elif len(cur_text) + len(para) + 1 <= max_chars:
                cur_text = f"{cur_text}\n{para}"
                cur_p_to = page_no
            else:
                chunks.append((cur_text, cur_p_from, cur_p_to))
                tail = cur_text[-overlap_chars:] if len(cur_text) > overlap_chars else cur_text
                cur_text = f"{tail}\n{para}".strip()
                cur_p_from = page_no
                cur_p_to = page_no

    if cur_text:
        chunks.append((cur_text, cur_p_from, cur_p_to))
    return chunks


def _resolve_doc_file(file_rel: str) -> Path | None:
    for base in (PROJECT_ROOT / "backend", PROJECT_ROOT):
        cand = base / file_rel
        if cand.is_file():
            return cand
    return None


def ingest_single_doc(db: Session, doc: RulesDoc, *, force: bool = False) -> int:
    """Ingest or re-chunk a single RulesDoc idempotently by file sha256."""
    if not doc.file_path:
        return 0
    file_path = _resolve_doc_file(doc.file_path)
    if file_path is None:
        logger.warning("rules_doc_file_missing", doc_key=doc.doc_key, file_path=doc.file_path)
        return 0

    new_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
    existing_count = (
        db.scalar(select(func.count()).select_from(RulesChunk).where(RulesChunk.doc_id == doc.id))
        or 0
    )
    if not force and doc.file_sha256 == new_sha and existing_count > 0:
        return 0

    pages = _extract_file_text(file_path)
    chunks = chunk_pages(pages)
    db.execute(delete(RulesChunk).where(RulesChunk.doc_id == doc.id))
    for idx, (text_val, p_from, p_to) in enumerate(chunks, start=1):
        db.add(
            RulesChunk(
                doc_id=doc.id,
                chunk_no=idx,
                text=text_val,
                page_from=p_from,
                page_to=p_to,
                effective_from=doc.effective_from,
                effective_to=doc.effective_to,
            )
        )
    doc.file_sha256 = new_sha
    db.flush()
    return len(chunks)


def ingest_manifest(
    db: Session,
    manifest_path: Path,
    *,
    force: bool = False,
) -> dict[str, int]:
    """Upsert all RulesDoc rows from a YAML manifest and ingest changed chunks."""
    entries = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or []
    docs_count = 0
    chunks_count = 0
    for entry in entries:
        doc_key = str(entry["doc_key"])
        eff_from = date.fromisoformat(str(entry["effective_from"]))
        eff_to = (
            date.fromisoformat(str(entry["effective_to"])) if entry.get("effective_to") else None
        )
        issued_on = date.fromisoformat(str(entry["issued_on"])) if entry.get("issued_on") else None
        file_rel = str(entry["file"]) if entry.get("file") else None
        verified = bool(entry.get("verified", False))

        doc = db.scalar(select(RulesDoc).where(RulesDoc.doc_key == doc_key))
        if doc is None:
            doc = RulesDoc(
                doc_key=doc_key,
                doc_type=str(entry["doc_type"]),
                number=entry.get("number"),
                title=str(entry["title"]),
                issued_on=issued_on,
                effective_from=eff_from,
                effective_to=eff_to,
                source_url=entry.get("source_url"),
                file_path=file_rel,
                verified=verified,
                verified_by=entry.get("verified_by"),
                verified_at=clock.now(session=db) if verified else None,
                verification_note=entry.get("verification_note"),
            )
            db.add(doc)
            db.flush()
        else:
            doc.doc_type = str(entry["doc_type"])
            doc.number = entry.get("number")
            doc.title = str(entry["title"])
            doc.issued_on = issued_on
            doc.effective_from = eff_from
            doc.effective_to = eff_to
            doc.source_url = entry.get("source_url")
            doc.file_path = file_rel
            doc.verified = verified
            doc.verified_by = entry.get("verified_by")
            doc.verification_note = entry.get("verification_note")
            if verified and doc.verified_at is None:
                doc.verified_at = clock.now(session=db)
            db.flush()

        docs_count += 1
        chunks_count += ingest_single_doc(db, doc, force=force)
    return {"docs": docs_count, "chunks_written": chunks_count}


@register_job("ingest_rules_doc")
def handle_ingest_rules_doc(
    db: Session,
    payload: dict[str, Any],
    _biz_id: uuid.UUID | None,
) -> None:
    doc_id = uuid.UUID(str(payload["doc_id"]))
    doc = db.get(RulesDoc, doc_id)
    if doc is not None:
        ingest_single_doc(db, doc, force=bool(payload.get("force", True)))
