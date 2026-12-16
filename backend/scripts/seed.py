"""Idempotent database and sandbox seeder (Section 16.1, Appendix B)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.core.config import PROJECT_ROOT, get_settings
from app.core.ids import sha256_text
from app.core.security import hash_password
from app.db.models.documents import Document, Finding, Invoice, InvoiceLine
from app.db.models.messaging import Conversation, InboundMessage, MediaBlob, OutboundMessage
from app.db.models.ops import AuditLog, Job, LlmCall
from app.db.models.recon import Gstr2bSnapshot, Nudge, PortalRecord, ReconItem, ReconRun
from app.db.models.rules import HsnRate, RuleParam, RulesChunk, RulesDoc
from app.db.models.tenancy import (
    AccountantClient,
    Business,
    Party,
    SessionModel,
    User,
)
from app.db.models.workflow import Approval, EwayDraft, ReturnDraft
from app.db.session import get_session_factory
from app.integrations.gstn_client import GstnClient
from app.jobs.worker import timeline_replay_lock
from app.services.audit import write_audit

STAGE_TARGET_TIMES = {
    "start": datetime.fromisoformat("2026-11-01T09:00:00+05:30"),
    "mid_month": datetime.fromisoformat("2026-11-12T09:00:00+05:30"),
    "month_end": datetime.fromisoformat("2026-12-14T10:30:00+05:30"),
}


def _seed_rules_manifest(db: Session, manifest_path: Path) -> dict[str, RulesDoc]:
    docs_raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or []
    docs_by_key: dict[str, RulesDoc] = {}
    for entry in docs_raw:
        doc_key = str(entry["doc_key"])
        existing = db.scalar(select(RulesDoc).where(RulesDoc.doc_key == doc_key))
        eff_from = date.fromisoformat(str(entry["effective_from"]))
        eff_to = (
            date.fromisoformat(str(entry["effective_to"])) if entry.get("effective_to") else None
        )
        issued_on = date.fromisoformat(str(entry["issued_on"])) if entry.get("issued_on") else None
        file_rel = entry.get("file")
        file_sha: str | None = None
        if file_rel:
            candidate = PROJECT_ROOT / "backend" / str(file_rel)
            if not candidate.exists():
                candidate = PROJECT_ROOT / str(file_rel)
            if candidate.exists():
                file_sha = hashlib.sha256(candidate.read_bytes()).hexdigest()

        if existing is None:
            doc = RulesDoc(
                doc_key=doc_key,
                doc_type=str(entry["doc_type"]),
                number=entry.get("number"),
                title=str(entry["title"]),
                issued_on=issued_on,
                effective_from=eff_from,
                effective_to=eff_to,
                source_url=entry.get("source_url"),
                file_path=str(file_rel) if file_rel else None,
                file_sha256=file_sha,
                verified=bool(entry.get("verified", False)),
                verified_by=entry.get("verified_by"),
                verified_at=clock.now(session=db) if entry.get("verified") else None,
                verification_note=entry.get("verification_note"),
            )
            db.add(doc)
            db.flush()
        else:
            doc = existing
            doc.doc_type = str(entry["doc_type"])
            doc.number = entry.get("number")
            doc.title = str(entry["title"])
            doc.issued_on = issued_on
            doc.effective_from = eff_from
            doc.effective_to = eff_to
            doc.source_url = entry.get("source_url")
            doc.file_path = str(file_rel) if file_rel else None
            doc.file_sha256 = file_sha
            doc.verified = bool(entry.get("verified", False))
            doc.verified_by = entry.get("verified_by")
            doc.verification_note = entry.get("verification_note")
            db.flush()
        docs_by_key[doc_key] = doc

        # Populate rules_chunks idempotently from fixture text if no chunks exist yet
        if file_rel:
            candidate = PROJECT_ROOT / "backend" / str(file_rel)
            if not candidate.exists():
                candidate = PROJECT_ROOT / str(file_rel)
            if candidate.exists():
                existing_chunks = db.scalar(
                    select(func.count()).select_from(RulesChunk).where(RulesChunk.doc_id == doc.id)
                )
                if not existing_chunks:
                    content = candidate.read_text(encoding="utf-8").strip()
                    if content:
                        db.add(
                            RulesChunk(
                                doc_id=doc.id,
                                chunk_no=1,
                                text=content,
                                page_from=1,
                                page_to=1,
                                effective_from=doc.effective_from,
                                effective_to=doc.effective_to,
                            )
                        )
    db.flush()
    return docs_by_key


def _seed_hsn_rates(db: Session, csv_path: Path, docs_by_key: dict[str, RulesDoc]) -> None:
    with csv_path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            prefix = row["hsn_prefix"].strip()
            eff_from = date.fromisoformat(row["effective_from"].strip())
            eff_to = (
                date.fromisoformat(row["effective_to"].strip())
                if row.get("effective_to", "").strip()
                else None
            )
            doc = docs_by_key[row["doc_key"].strip()]
            verified = row.get("verified", "false").strip().lower() == "true"
            existing = db.scalar(
                select(HsnRate).where(
                    HsnRate.hsn_prefix == prefix,
                    HsnRate.effective_from == eff_from,
                )
            )
            if existing is None:
                db.add(
                    HsnRate(
                        hsn_prefix=prefix,
                        description=row["description"].strip(),
                        rate_bp=int(row["rate_bp"]),
                        cess_bp=int(row.get("cess_bp") or 0),
                        effective_from=eff_from,
                        effective_to=eff_to,
                        rules_doc_id=doc.id,
                        source_locator=row.get("source_locator", "").strip() or None,
                        verified=verified,
                    )
                )
    db.flush()


def _seed_rule_params(db: Session, yaml_path: Path, docs_by_key: dict[str, RulesDoc]) -> None:
    entries = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or []
    for entry in entries:
        key = str(entry["key"])
        scope = str(entry.get("scope", "ALL"))
        eff_from = date.fromisoformat(str(entry["effective_from"]))
        eff_to = (
            date.fromisoformat(str(entry["effective_to"])) if entry.get("effective_to") else None
        )
        doc_key = entry.get("doc_key")
        doc_id = docs_by_key[str(doc_key)].id if doc_key else None
        existing = db.scalar(
            select(RuleParam).where(
                RuleParam.key == key,
                RuleParam.scope == scope,
                RuleParam.effective_from == eff_from,
            )
        )
        if existing is None:
            db.add(
                RuleParam(
                    key=key,
                    scope=scope,
                    value=entry["value"],
                    effective_from=eff_from,
                    effective_to=eff_to,
                    rules_doc_id=doc_id,
                    is_policy=bool(entry.get("is_policy", False)),
                    verified=bool(entry.get("verified", False)),
                )
            )
    db.flush()


def _clear_demo_data(db: Session) -> None:
    """Remove existing demo rows while preserving audit append-only rules on clean reset."""
    # Disable audit trigger strictly for demo reset truncation/reseed
    from sqlalchemy import text

    db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER trg_audit_log_append_only"))
    try:
        for model in (
            ReturnDraft,
            EwayDraft,
            Nudge,
            ReconItem,
            ReconRun,
            PortalRecord,
            Gstr2bSnapshot,
            Finding,
            InvoiceLine,
            Invoice,
            OutboundMessage,
            Approval,
            Document,
            InboundMessage,
            MediaBlob,
            Conversation,
            Job,
            LlmCall,
            AuditLog,
            Party,
            AccountantClient,
            Business,
            SessionModel,
        ):
            db.execute(delete(model))
        db.execute(delete(User).where(User.is_demo.is_(True)))
        db.flush()
    finally:
        db.execute(text("ALTER TABLE audit_log ENABLE TRIGGER trg_audit_log_append_only"))


def seed_all(
    db: Session,
    *,
    stage: str = "start",
    if_empty: bool = False,
    gstn_client: GstnClient | None = None,
) -> dict[str, Any]:
    """Seed rules, master data, demo accounts/businesses, and sandbox records."""
    if stage not in STAGE_TARGET_TIMES:
        raise ValueError(f"Unknown stage {stage!r}; expected one of {sorted(STAGE_TARGET_TIMES)}")

    if if_empty:
        existing_biz = db.scalar(select(func.count()).select_from(Business)) or 0
        if existing_biz > 0:
            return {"status": "skipped_not_empty", "businesses": existing_biz}

    with timeline_replay_lock(db.get_bind()):
        return _seed_all_locked(db, stage=stage, gstn_client=gstn_client)


def _seed_all_locked(
    db: Session,
    *,
    stage: str,
    gstn_client: GstnClient | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    seeds_dir = settings.resolve_path("data/seeds")

    clock.freeze_at(db, STAGE_TARGET_TIMES["start"])
    docs_by_key = _seed_rules_manifest(db, seeds_dir / "rules_manifest.yaml")
    _seed_hsn_rates(db, seeds_dir / "hsn_rates.csv", docs_by_key)
    _seed_rule_params(db, seeds_dir / "rule_params.yaml", docs_by_key)

    _clear_demo_data(db)

    scenario = yaml.safe_load((seeds_dir / "demo_scenario.yaml").read_text(encoding="utf-8"))
    ca_pass = settings.demo_accountant_password or "demo-ca-pass"
    adm_pass = settings.demo_admin_password or "demo-admin-pass"

    ca_hash = hash_password(ca_pass)
    adm_hash = hash_password(adm_pass)

    users_by_key: dict[str, User] = {}
    for adm in scenario["users"]["admins"]:
        u = User(
            role="ADMIN",
            full_name=adm["full_name"],
            email=adm["email"],
            password_hash=adm_hash,
            preferred_lang="en",
            is_demo=True,
        )
        db.add(u)
        users_by_key[adm["key"]] = u

    for acc in scenario["users"]["accountants"]:
        u = User(
            role="ACCOUNTANT",
            full_name=acc["full_name"],
            email=acc["email"],
            password_hash=ca_hash,
            preferred_lang="en",
            is_demo=True,
        )
        db.add(u)
        users_by_key[acc["key"]] = u

    db.flush()

    businesses_by_key: dict[str, Business] = {}
    for bkey, bcfg in scenario["businesses"].items():
        owner_cfg = bcfg["owner"]
        owner_user = User(
            role="OWNER",
            full_name=owner_cfg["full_name"],
            phone_e164=owner_cfg["phone"],
            preferred_lang=owner_cfg["preferred_lang"],
            is_demo=True,
        )
        db.add(owner_user)
        db.flush()

        consent_raw = bcfg.get("consent_at")
        consent_dt = (
            datetime.fromisoformat(consent_raw) if consent_raw else STAGE_TARGET_TIMES["start"]
        )
        biz = Business(
            legal_name=bcfg["legal_name"],
            trade_name=bcfg.get("trade_name") or bcfg["legal_name"].replace(" (Demo)", ""),
            gstin=bcfg["gstin"],
            state_code=bcfg["gstin"][:2],
            address_line=bcfg.get("address_line"),
            city=bcfg.get("city"),
            pincode=bcfg.get("pincode"),
            filing_frequency=bcfg.get("filing_frequency", "MONTHLY"),
            owner_user_id=owner_user.id,
            preferred_lang=owner_cfg["preferred_lang"],
            consent_at=consent_dt,
            consent_version="v1.0-demo",
            is_demo=True,
        )
        db.add(biz)
        db.flush()
        businesses_by_key[bkey] = biz

        db.add(
            Conversation(
                phone_e164=owner_cfg["phone"],
                business_id=biz.id,
                lang=owner_cfg["preferred_lang"],
            )
        )
        write_audit(
            db,
            actor_type="SYSTEM",
            actor_id="seed",
            business_id=biz.id,
            action="BUSINESS_SEEDED",
            entity_type="BUSINESS",
            entity_id=str(biz.id),
            data={"gstin": biz.gstin, "stage": stage},
        )

    for acc in scenario["users"]["accountants"]:
        acc_user = users_by_key[acc["key"]]
        for client_key in acc["clients"]:
            db.add(
                AccountantClient(
                    accountant_user_id=acc_user.id,
                    business_id=businesses_by_key[client_key].id,
                )
            )

    kittur_biz = businesses_by_key["BIZ_KITTUR"]
    for _pkey, pcfg in scenario["parties"].items():
        gstin = pcfg.get("gstin")
        db.add(
            Party(
                business_id=kittur_biz.id,
                kind=pcfg["kind"],
                name=pcfg["name"],
                gstin=gstin,
                state_code=gstin[:2] if gstin else None,
                phone_e164=pcfg.get("phone"),
                preferred_lang=pcfg.get("lang", "en"),
                city=pcfg.get("city"),
                pincode=pcfg.get("pincode"),
                transporter_id=gstin if pcfg["kind"] == "TRANSPORTER" else None,
            )
        )

    db.flush()

    if gstn_client is None:
        from app.main import create_app

        sandbox_app = create_app()
        gstn_client = GstnClient(transport=httpx.ASGITransport(app=sandbox_app))
    gstn_client.admin_reset()

    clock.freeze_at(db, STAGE_TARGET_TIMES["start"])
    db.commit()

    if stage in ("mid_month", "month_end"):
        from sqlalchemy.orm import sessionmaker

        from app.services.demo import apply_timeline_through

        bind = db.get_bind()
        sf = sessionmaker(bind=bind, autoflush=False, expire_on_commit=False)
        apply_timeline_through(sf, STAGE_TARGET_TIMES[stage], gstn_client=gstn_client)

    return {
        "status": "seeded",
        "stage": stage,
        "clock_ist": STAGE_TARGET_TIMES[stage].astimezone(IST).isoformat(),
        "businesses": len(businesses_by_key),
    }


def deterministic_uuid(name: str) -> uuid.UUID:
    return uuid.UUID(sha256_text(name)[:32])


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed MunimAI database and sandbox.")
    parser.add_argument(
        "--stage",
        choices=("start", "mid_month", "month_end"),
        default="start",
    )
    parser.add_argument("--if-empty", action="store_true")
    args = parser.parse_args()

    session_factory = get_session_factory()
    with session_factory() as db:
        result = seed_all(db, stage=args.stage, if_empty=args.if_empty)
    print(result)


if __name__ == "__main__":
    main()
