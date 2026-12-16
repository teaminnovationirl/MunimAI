"""Document upload, listing, and media streaming routes (Section 11)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_business, get_authorized_business_mut
from app.db.models.documents import Document
from app.db.models.messaging import MediaBlob
from app.db.models.tenancy import Business, User
from app.db.session import get_db
from app.jobs.queue import enqueue_job
from app.services.audit import write_audit
from app.services.media import downscale_image_max_side, sanitize_bill_upload

router = APIRouter(prefix="/businesses/{bid}/documents", tags=["documents"])


@router.post("")
def upload_document(
    file: UploadFile = File(...),
    auth: tuple[Business, User] = Depends(get_authorized_business_mut),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload a bill image or PDF from the accountant dashboard and enqueue capture."""
    biz, actor = auth
    raw = file.file.read()
    sanitized = sanitize_bill_upload(raw)

    existing_blob = db.scalar(
        select(MediaBlob).where(
            MediaBlob.business_id == biz.id,
            MediaBlob.sha256 == sanitized.sha256,
        )
    )
    if existing_blob is None:
        blob_id = uuid.uuid4()
        db.execute(
            pg_insert(MediaBlob).values(
                id=blob_id,
                business_id=biz.id,
                sha256=sanitized.sha256,
                mime=sanitized.mime,
                size_bytes=sanitized.size_bytes,
                bytes=sanitized.data,
                width=sanitized.width,
                height=sanitized.height,
            )
        )
        db.flush()
    else:
        blob_id = existing_blob.id

    doc = Document(
        business_id=biz.id,
        media_id=blob_id,
        source="DASHBOARD_UPLOAD",
        status="RECEIVED",
        phash=sanitized.phash,
    )
    db.add(doc)
    db.flush()

    write_audit(
        db,
        actor_type="USER",
        actor_id=str(actor.id),
        business_id=biz.id,
        action="DOCUMENT_UPLOADED",
        entity_type="DOCUMENT",
        entity_id=str(doc.id),
        data={"filename": file.filename, "mime": sanitized.mime},
    )
    enqueue_job(
        db,
        kind="run_capture",
        payload={"document_id": str(doc.id)},
        business_id=biz.id,
        dedupe_key=f"capture:{doc.id}",
    )
    return {"id": str(doc.id), "status": doc.status, "media_id": str(blob_id)}


@router.get("")
def list_documents(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List documents for a business."""
    stmt = select(Document).where(Document.business_id == biz.id)
    if status:
        stmt = stmt.where(Document.status == status)
    rows = db.scalars(stmt.order_by(Document.created_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": str(d.id),
                "media_id": str(d.media_id),
                "source": d.source,
                "status": d.status,
                "quality": d.quality,
                "page_count": d.page_count,
                "created_at": d.created_at.isoformat(),
            }
            for d in rows
        ],
        "next_cursor": None,
    }


@router.get("/{doc_id}/media")
def stream_document_media(
    doc_id: uuid.UUID,
    biz: Business = Depends(get_authorized_business),
    db: Session = Depends(get_db),
) -> Response:
    """Stream downscaled document media with private cache headers (INV-08)."""
    doc = db.scalar(select(Document).where(Document.id == doc_id, Document.business_id == biz.id))
    if doc is None:
        return Response(status_code=404)
    blob = db.get(MediaBlob, doc.media_id)
    if blob is None:
        return Response(status_code=404)
    out_bytes = (
        downscale_image_max_side(bytes(blob.bytes), 1600)
        if blob.mime.startswith("image/")
        else bytes(blob.bytes)
    )
    return Response(
        content=out_bytes,
        media_type=blob.mime,
        headers={"Cache-Control": "private, max-age=300"},
    )
