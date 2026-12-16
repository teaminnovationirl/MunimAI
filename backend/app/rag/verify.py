"""Quote-level verification and number grounding for rule answers (Section 8.4.3 & INV-05)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.llm.schemas import RuleAnswer
from app.rag.retrieve import RetrievedChunk

_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip()).lower()


@dataclass(frozen=True)
class VerifiedRuleResult:
    answerable: bool
    status: str  # CITED | UNVERIFIED | NO_SOURCE
    answer: str
    rule_verified: bool
    citations: list[dict[str, Any]]
    failure_reason: str | None = None


def verify_rule_answer(
    raw_answer: RuleAnswer,
    *,
    chunks_by_id: dict[str, RetrievedChunk],
    allowed_extra_text: str = "",
) -> VerifiedRuleResult:
    """Enforce exact chunk quote verification and number provenance (Section 8.4.3)."""
    if not raw_answer.answerable or not raw_answer.citations:
        return VerifiedRuleResult(
            answerable=False,
            status="NO_SOURCE",
            answer="",
            rule_verified=False,
            citations=[],
            failure_reason="Model marked question unanswerable or gave no citations",
        )

    verified_citations: list[dict[str, Any]] = []
    cited_corpus_pieces: list[str] = [allowed_extra_text]
    all_docs_verified = True

    for cit in raw_answer.citations:
        chunk = chunks_by_id.get(cit.chunk_id)
        if chunk is None:
            return VerifiedRuleResult(
                answerable=False,
                status="NO_SOURCE",
                answer="",
                rule_verified=False,
                citations=[],
                failure_reason=f"Unknown cited chunk_id {cit.chunk_id}",
            )

        words = cit.quote.split()
        if not (8 <= len(words) <= 40):
            return VerifiedRuleResult(
                answerable=False,
                status="NO_SOURCE",
                answer="",
                rule_verified=False,
                citations=[],
                failure_reason=f"Citation quote word count {len(words)} outside [8, 40]",
            )

        if _norm_ws(cit.quote) not in _norm_ws(chunk.text):
            return VerifiedRuleResult(
                answerable=False,
                status="NO_SOURCE",
                answer="",
                rule_verified=False,
                citations=[],
                failure_reason="Citation quote not found verbatim in retrieved chunk",
            )

        if not chunk.verified:
            all_docs_verified = False

        cited_corpus_pieces.append(chunk.text)
        verified_citations.append(
            {
                "chunk_id": str(chunk.chunk_id),
                "doc_key": chunk.doc_key,
                "doc_number": chunk.doc_number,
                "doc_title": chunk.doc_title,
                "quote": cit.quote,
                "verified": chunk.verified,
                "effective_from": chunk.effective_from.isoformat(),
                "effective_to": chunk.effective_to.isoformat() if chunk.effective_to else None,
            }
        )

    # Number provenance check (INV-01 / Section 8.4.3)
    combined_source = " ".join(cited_corpus_pieces)
    allowed_nums = set(_NUMBER_RE.findall(combined_source.replace(",", "")))
    answer_nums = _NUMBER_RE.findall(raw_answer.answer.replace(",", ""))
    for num in answer_nums:
        if num not in allowed_nums:
            return VerifiedRuleResult(
                answerable=False,
                status="NO_SOURCE",
                answer="",
                rule_verified=False,
                citations=[],
                failure_reason=f"Answer contains ungrounded number {num!r}",
            )

    return VerifiedRuleResult(
        answerable=True,
        status="CITED" if all_docs_verified else "UNVERIFIED",
        answer=raw_answer.answer,
        rule_verified=all_docs_verified,
        citations=verified_citations,
        failure_reason=None,
    )
