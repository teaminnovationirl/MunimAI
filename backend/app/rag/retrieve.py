"""Effective-dated PostgreSQL FTS rules retriever (Section 8.4.2)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models.rules import RulesChunk, RulesDoc


@dataclass(frozen=True)
class RetrievedChunk:
    """One retrieved chunk from rules_chunks joined with rules_docs metadata."""

    chunk_id: uuid.UUID
    doc_id: uuid.UUID
    doc_key: str
    doc_type: str
    doc_number: str | None
    doc_title: str
    chunk_no: int
    text: str
    effective_from: date
    effective_to: date | None
    verified: bool
    rank: float


_VERNACULAR_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("ಜಿಎಸ್‌ಟಿ", " gst "),
    ("ಜಿಎಸ್ಟಿ", " gst "),
    ("जीएसटी", " gst "),
    ("ಸಿಮೆಂಟ್", " cement "),
    ("सीमेंट", " cement "),
    ("ಇ-ವೇ", " eway e-way "),
    ("ई-वे", " eway e-way "),
    ("ದರ", " rate "),
    ("दर", " rate "),
    ("ನಿಯಮ", " rule "),
    ("नियम", " rule "),
    ("ಕ್ರೆಡಿಟ್", " itc credit "),
    ("क्रेडिट", " itc credit "),
    ("ಹುಬ್ಬಳ್ಳಿ", " hubballi "),
    ("ಬೆಳಗಾವಿ", " belagavi "),
    ("ಮಿತಿ", " threshold "),
    ("सीमा", " threshold "),
)


def _prepare_fts_query(query: str) -> str:
    q = query.strip()
    for src, dst in _VERNACULAR_REPLACEMENTS:
        if src in q:
            q = q.replace(src, dst)
    q = re.sub(r"\bgstr-?([123]b?)\b", r"gstr-\1", q, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", q).strip()


def _sanitize_or_query(question: str) -> str:
    tokens = [
        t
        for t in re.findall(r"[A-Za-z0-9\-]{3,}", question)
        if t.lower()
        not in {
            "what",
            "when",
            "where",
            "which",
            "whose",
            "does",
            "have",
            "with",
            "from",
            "that",
            "this",
            "for",
            "and",
            "the",
            "can",
            "are",
            "how",
            "not",
            "gst",
            "tax",
            "rule",
            "rules",
        }
    ]
    return " OR ".join(tokens[:8])


def search_rules(
    db: Session,
    *,
    query: str,
    as_of_date: date,
    k: int = 8,
) -> list[RetrievedChunk]:
    """Retrieve effective chunks as of ``as_of_date`` ordered by Postgres FTS rank."""
    base_filter = (
        RulesDoc.superseded_by.is_(None),
        RulesChunk.effective_from <= as_of_date,
        or_(RulesChunk.effective_to.is_(None), RulesChunk.effective_to >= as_of_date),
    )

    clean_q = _prepare_fts_query(query)
    if not clean_q:
        return []

    tsq = func.websearch_to_tsquery("english", clean_q)
    rank_expr = func.ts_rank_cd(RulesChunk.tsv, tsq)
    stmt = (
        select(RulesChunk, RulesDoc, rank_expr.label("rank"))
        .join(RulesDoc, RulesChunk.doc_id == RulesDoc.id)
        .where(*base_filter, RulesChunk.tsv.op("@@")(tsq))
        .order_by(rank_expr.desc(), RulesChunk.effective_from.desc())
        .limit(k)
    )
    rows = db.execute(stmt).all()

    if not rows:
        or_q = _sanitize_or_query(clean_q)
        if or_q:
            tsq_or = func.websearch_to_tsquery("english", or_q)
            rank_or = func.ts_rank_cd(RulesChunk.tsv, tsq_or)
            stmt_or = (
                select(RulesChunk, RulesDoc, rank_or.label("rank"))
                .join(RulesDoc, RulesChunk.doc_id == RulesDoc.id)
                .where(*base_filter, RulesChunk.tsv.op("@@")(tsq_or))
                .order_by(rank_or.desc(), RulesChunk.effective_from.desc())
                .limit(k)
            )
            rows = db.execute(stmt_or).all()

    out: list[RetrievedChunk] = []
    for chunk, doc, rank in rows:
        out.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                doc_id=doc.id,
                doc_key=doc.doc_key,
                doc_type=doc.doc_type,
                doc_number=doc.number,
                doc_title=doc.title,
                chunk_no=chunk.chunk_no,
                text=chunk.text,
                effective_from=chunk.effective_from,
                effective_to=chunk.effective_to,
                verified=bool(doc.verified),
                rank=float(rank or 0.0),
            )
        )
    return out
