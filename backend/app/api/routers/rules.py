"""Rules knowledge, HSN rate lookup, rules Q&A, and admin verification endpoints (Section 11)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authorized_business,
    get_current_actor,
    require_roles_csrf,
)
from app.core.clock import clock
from app.core.errors import ProblemDetailError
from app.db.models.messaging import OutboundMessage
from app.db.models.rules import HsnRate, RuleParam, RulesDoc
from app.db.models.tenancy import Business, User
from app.db.session import get_db
from app.jobs.queue import enqueue_job
from app.rag.answer import answer_gst_question
from app.rag.ingest import ingest_single_doc
from app.services.audit import write_audit
from app.services.auth import AuthenticatedActor
from app.services.rules import get_rate

router = APIRouter(prefix="/rules", tags=["rules"])


class AskRuleReq(BaseModel):
    question: str
    as_of_date: date | None = None
    business_id: uuid.UUID | None = None
    lang: str = "en"


class VerifyDocReq(BaseModel):
    verification_note: str | None = None


@router.post("/ask")
def ask_rule_question(
    body: AskRuleReq,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Answer a GST rules/rate/e-way question with citations or escalate NO_SOURCE."""
    if body.business_id is not None:
        get_authorized_business(body.business_id, actor=actor, db=db)
    return answer_gst_question(
        db,
        question=body.question,
        business_id=body.business_id,
        as_of_date=body.as_of_date,
        lang=body.lang,
    )


@router.get("/rate")
def lookup_rate_endpoint(
    hsn: str = Query(..., min_length=2, max_length=8),
    on_date: date | None = Query(default=None),
    _actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    eff_date = on_date or clock.today_ist(session=db)
    res = get_rate(db, hsn, eff_date)
    if res is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="HSN rate not found",
            detail=f"No effective rate for HSN {hsn} on {eff_date.isoformat()}.",
            code="HSN_RATE_NOT_FOUND",
        )
    return {
        "hsn_prefix": res.hsn_prefix,
        "description": res.description,
        "rate_bp": res.rate_bp,
        "cess_bp": res.cess_bp,
        "effective_from": res.effective_from.isoformat(),
        "effective_to": res.effective_to.isoformat() if res.effective_to else None,
        "doc_key": res.doc_key,
        "doc_number": res.doc_number,
        "doc_title": res.doc_title,
        "verified": res.verified,
    }


@router.get("/docs")
def list_rules_docs(
    _actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.scalars(select(RulesDoc).order_by(RulesDoc.doc_key.asc())).all()
    return {
        "items": [
            {
                "id": str(d.id),
                "doc_key": d.doc_key,
                "doc_type": d.doc_type,
                "number": d.number,
                "title": d.title,
                "effective_from": d.effective_from.isoformat(),
                "effective_to": d.effective_to.isoformat() if d.effective_to else None,
                "source_url": d.source_url,
                "verified": d.verified,
                "verified_by": d.verified_by,
                "verified_at": d.verified_at.isoformat() if d.verified_at else None,
                "verification_note": d.verification_note,
            }
            for d in rows
        ]
    }


@router.get("/params")
def list_rule_params(
    _actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    docs = {d.id: d.doc_key for d in db.scalars(select(RulesDoc)).all()}
    rows = db.scalars(select(RuleParam).order_by(RuleParam.key.asc(), RuleParam.scope.asc())).all()
    return {
        "items": [
            {
                "id": str(p.id),
                "key": p.key,
                "scope": p.scope,
                "value": p.value,
                "effective_from": p.effective_from.isoformat(),
                "effective_to": p.effective_to.isoformat() if p.effective_to else None,
                "doc_key": docs.get(p.rules_doc_id) if p.rules_doc_id else "POLICY-MUNIMAI",
                "is_policy": p.is_policy,
                "verified": p.verified,
            }
            for p in rows
        ]
    }


@router.get("/hsn-rates")
def list_hsn_rates(
    _actor: AuthenticatedActor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    docs = {d.id: d.doc_key for d in db.scalars(select(RulesDoc)).all()}
    rows = db.scalars(
        select(HsnRate).order_by(HsnRate.hsn_prefix.asc(), HsnRate.effective_from.asc())
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "hsn_prefix": r.hsn_prefix,
                "description": r.description,
                "rate_bp": r.rate_bp,
                "cess_bp": r.cess_bp,
                "effective_from": r.effective_from.isoformat(),
                "effective_to": r.effective_to.isoformat() if r.effective_to else None,
                "doc_key": docs.get(r.rules_doc_id),
                "verified": r.verified,
            }
            for r in rows
        ]
    }


@router.get("/escalations/{bid}")
def list_rule_escalations(
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.scalars(
        select(OutboundMessage)
        .where(
            OutboundMessage.business_id == biz.id,
            OutboundMessage.audience == "ACCOUNTANT",
            OutboundMessage.kind == "rules.no_source_escalation",
        )
        .order_by(OutboundMessage.created_at.desc())
        .limit(50)
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "body": r.body,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.post("/docs/{doc_id}/verify")
def verify_rules_doc(
    doc_id: uuid.UUID,
    body: VerifyDocReq,
    admin: User = Depends(require_roles_csrf("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.get(RulesDoc, doc_id)
    if doc is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Rule document not found",
            detail="Rule document not found.",
            code="RULE_DOC_NOT_FOUND",
        )
    doc.verified = True
    doc.verified_by = admin.full_name
    doc.verified_at = clock.now(session=db)
    if body.verification_note is not None:
        doc.verification_note = body.verification_note
    db.flush()
    write_audit(
        db,
        actor_type="USER",
        actor_id=str(admin.id),
        business_id=None,
        action="RULE_DOC_VERIFIED",
        entity_type="RULES_DOC",
        entity_id=str(doc.id),
        data={"doc_key": doc.doc_key, "verified_by": admin.full_name},
    )
    return {"id": str(doc.id), "doc_key": doc.doc_key, "verified": True}


@router.post("/docs/{doc_id}/ingest")
def ingest_rules_doc_endpoint(
    doc_id: uuid.UUID,
    sync: bool = Query(default=True),
    _admin: User = Depends(require_roles_csrf("ADMIN")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.get(RulesDoc, doc_id)
    if doc is None:
        raise ProblemDetailError(
            status=status.HTTP_404_NOT_FOUND,
            title="Rule document not found",
            detail="Rule document not found.",
            code="RULE_DOC_NOT_FOUND",
        )
    if sync:
        written = ingest_single_doc(db, doc, force=True)
        return {"doc_key": doc.doc_key, "chunks_written": written, "status": "DONE"}
    job_id = enqueue_job(
        db,
        kind="ingest_rules_doc",
        payload={"doc_id": str(doc.id), "force": True},
        dedupe_key=f"ingest_doc:{doc.id}:{clock.now(session=db).timestamp()}",
    )
    return {"doc_key": doc.doc_key, "job_id": str(job_id) if job_id else None, "status": "QUEUED"}
