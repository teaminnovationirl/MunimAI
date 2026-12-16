"""Rules service: effective-dated HSN rates, rule_params lookup, and rules docs helpers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.rules import HsnRate, RuleParam, RulesDoc
from app.domain.errors import RuleParamMissing
from app.domain.rates import HsnRateRow, lookup_hsn_rate


@dataclass(frozen=True)
class RateLookupResult:
    """Resolved HSN rate with its source RulesDoc citation."""

    hsn_prefix: str
    description: str
    rate_bp: int
    cess_bp: int
    effective_from: date
    effective_to: date | None
    rules_doc_id: uuid.UUID
    doc_key: str
    doc_number: str | None
    doc_title: str
    source_locator: str | None
    verified: bool


@dataclass(frozen=True)
class RuleParamResult:
    """Resolved rule parameter with citation."""

    id: uuid.UUID
    key: str
    scope: str
    value: object
    effective_from: date
    effective_to: date | None
    rules_doc_id: uuid.UUID | None
    doc_key: str | None
    is_policy: bool
    verified: bool


def get_rate(db: Session, hsn: str, on_date: date) -> RateLookupResult | None:
    """Look up effective HSN rate on ``on_date`` using longest-prefix matching."""
    rows = db.execute(
        select(HsnRate, RulesDoc).join(RulesDoc, HsnRate.rules_doc_id == RulesDoc.id)
    ).all()
    domain_rows = [
        HsnRateRow(
            hsn_prefix=hr.hsn_prefix,
            description=hr.description,
            rate_bp=hr.rate_bp,
            cess_bp=hr.cess_bp,
            effective_from=hr.effective_from,
            effective_to=hr.effective_to,
            doc_key=doc.doc_key,
            rules_doc_id=str(doc.id),
            source_locator=hr.source_locator,
            verified=bool(hr.verified and doc.verified),
        )
        for hr, doc in rows
    ]
    match = lookup_hsn_rate(hsn, on_date, domain_rows)
    if match is None or match.rules_doc_id is None:
        return None
    doc_uuid = uuid.UUID(match.rules_doc_id)
    doc = db.get(RulesDoc, doc_uuid)
    if doc is None:
        return None
    return RateLookupResult(
        hsn_prefix=match.hsn_prefix,
        description=match.description,
        rate_bp=match.rate_bp,
        cess_bp=match.cess_bp,
        effective_from=match.effective_from,
        effective_to=match.effective_to,
        rules_doc_id=doc.id,
        doc_key=doc.doc_key,
        doc_number=doc.number,
        doc_title=doc.title,
        source_locator=match.source_locator,
        verified=match.verified,
    )


def _scope_candidates(scope: str) -> list[str]:
    """Build scope fallback order: e.g. 'INTRA:29' -> ['INTRA:29', 'INTRA', 'ALL']."""
    candidates = [scope]
    if ":" in scope:
        candidates.append(scope.split(":", 1)[0])
    if "ALL" not in candidates:
        candidates.append("ALL")
    return candidates


def get_param(db: Session, key: str, scope: str, on_date: date) -> RuleParamResult:
    """Resolve an effective-dated rule parameter by scope specificity; raise if missing."""
    candidates = _scope_candidates(scope)
    rows = db.execute(
        select(RuleParam, RulesDoc)
        .outerjoin(RulesDoc, RuleParam.rules_doc_id == RulesDoc.id)
        .where(
            RuleParam.key == key,
            RuleParam.scope.in_(candidates),
            RuleParam.effective_from <= on_date,
        )
        .order_by(RuleParam.effective_from.desc())
    ).all()

    for cand_scope in candidates:
        for param, doc in rows:
            if param.scope == cand_scope and (
                param.effective_to is None or on_date <= param.effective_to
            ):
                return RuleParamResult(
                    id=param.id,
                    key=param.key,
                    scope=param.scope,
                    value=param.value,
                    effective_from=param.effective_from,
                    effective_to=param.effective_to,
                    rules_doc_id=param.rules_doc_id,
                    doc_key=doc.doc_key if doc is not None else None,
                    is_policy=param.is_policy,
                    verified=bool(param.verified and (doc.verified if doc is not None else True)),
                )
    raise RuleParamMissing(f"Missing rule parameter {key!r} for scope={scope!r} on {on_date}")
