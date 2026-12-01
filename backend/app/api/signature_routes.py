"""Read-only access to electronic signatures and integrity verification. There is deliberately no create / update / delete here:
signatures are only ever created as part of the action they sign (see app/esign.py)."""
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import esign
from app.api.deps import current_user, require
from app.db.session import get_db
from app.models import ElectronicSignature, User

router = APIRouter(prefix="/api/signatures", tags=["signatures"])


def _out(s: ElectronicSignature) -> dict:
    return {"id": s.id, "signed_at": s.signed_at, "user_id": s.user_id, "signer_name": s.signer_name, "employee_code": s.employee_code,
            "designation": s.designation, "department": s.department, "meaning": s.meaning, "entity_type": s.entity_type,
            "entity_id": s.entity_id, "entity_label": s.entity_label, "comment": s.comment, "content_hash": s.content_hash,
            "signature_hash": s.signature_hash, "manifest": esign.manifest(s)}


@router.get("")
def list_signatures(entity_type: str | None = None, entity_id: int | None = None, user_id: int | None = None,
                    date_from: date | None = None, date_to: date | None = None, limit: int = Query(200, ge=1, le=1000),
                    db: Session = Depends(get_db), _: User = Depends(require("signature:read"))):
    stmt = select(ElectronicSignature).order_by(ElectronicSignature.id.desc()).limit(limit)
    if entity_type:
        stmt = stmt.where(ElectronicSignature.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(ElectronicSignature.entity_id == entity_id)
    if user_id:
        stmt = stmt.where(ElectronicSignature.user_id == user_id)
    if date_from:
        stmt = stmt.where(ElectronicSignature.signed_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        stmt = stmt.where(ElectronicSignature.signed_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    return [_out(s) for s in db.scalars(stmt)]


@router.get("/record/{entity_type}/{entity_id}")
def signatures_of_record(entity_type: str, entity_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """The signatures on one record (shown with the record, like a printed signature block)."""
    rows = db.scalars(select(ElectronicSignature).where(ElectronicSignature.entity_type == entity_type,
                                                        ElectronicSignature.entity_id == entity_id).order_by(ElectronicSignature.id))
    return [_out(s) for s in rows]


@router.get("/verify")
def verify(db: Session = Depends(get_db), _: User = Depends(require("signature:read"))):
    """Re-compute the signature chain and check every signed record against its content at signing time."""
    return esign.verify(db)
