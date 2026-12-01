"""Electronic signatures (21 CFR Part 11 / Annex 11 style, as a demonstrable application - not a validated system).

What a signature is here:
* the signer RE-ENTERS THEIR PASSWORD at the moment of signing (being logged in is not enough); a wrong password is refused,
  logged and counts towards the normal account lockout;
* it records WHO (name, employee code, designation, department - copied, so it stays readable later), WHAT it means
  ("Approved for release", "Read and understood" ...), WHICH record and WHEN;
* it is BOUND TO THE RECORD: a digest of the record's content at signing time is stored, so a later change to the record is detectable
  and a signature cannot be moved to another record;
* it is APPEND-ONLY and CHAINED: each row's hash covers the previous row's hash, so changing or deleting any signature breaks the chain.
  There is no update / delete anywhere in the application; `verify()` re-computes everything.
The functions never commit: the caller commits together with the signed action, so a refused action leaves no signature behind.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core import guard
from app.core.security import verify_password
from app.models import (AuditLog, Document, DocumentVersion, ElectronicSignature, Formulation, Inspection, ManufacturingOrder,
                        ProductionPlan, PurchaseOrder, Recall, Requisition, User)
from app.services import get_setting_int

log = logging.getLogger("pharma.esign")
GENESIS = "0" * 64
# policy settings (0 / 1, administrators, Account page): sign QC release decisions / SOP approvals / SOP acknowledgements
POLICY = {"inspection": "esign_inspections", "document": "esign_documents", "training": "esign_training", "recall": "esign_recalls"}


class SignIn(BaseModel):
    """Optional body of an approve / reject call: the password is the signature when a signature is required."""
    password: str | None = Field(default=None, max_length=200)
    comment: str | None = Field(default=None, max_length=300)


def required(db: Session, kind: str) -> bool:
    return bool(get_setting_int(db, POLICY[kind]))


# ------------------------------------------------------------------ what exactly was signed
def _n(x) -> float:
    return round(float(x), 6)


def content_of(db: Session, entity_type: str, entity_id: int) -> dict | None:
    """The part of a record that a signature vouches for (never its status, which changes by design)."""
    if entity_type == "purchase_order":
        e = db.get(PurchaseOrder, entity_id)
        return e and {"number": e.po_number, "supplier_id": e.supplier_id,
                      "items": sorted([i.material_id, _n(i.quantity), _n(i.unit_price)] for i in e.items)}
    if entity_type == "requisition":
        e = db.get(Requisition, entity_id)
        return e and {"number": e.pr_number, "department_id": e.department_id, "needed_by": str(e.needed_by),
                      "items": sorted([i.material_id, _n(i.quantity)] for i in e.items)}
    if entity_type == "production_plan":
        e = db.get(ProductionPlan, entity_id)
        return e and {"number": e.plan_number, "product_id": e.product_id, "qty": _n(e.planned_qty),
                      "start": str(e.planned_start), "end": str(e.planned_end)}
    if entity_type == "formulation":
        e = db.get(Formulation, entity_id)
        return e and {"product_id": e.product_id, "version": e.version, "batch_size": _n(e.batch_size),
                      "items": sorted([i.material_id, _n(i.quantity)] for i in e.items)}
    if entity_type == "manufacturing_order":
        e = db.get(ManufacturingOrder, entity_id)
        return e and {"number": e.mo_number, "formulation_id": e.formulation_id, "product_id": e.product_id, "qty": _n(e.planned_qty)}
    if entity_type == "recall":
        e = db.get(Recall, entity_id)
        return e and {"number": e.recall_number, "title": e.title, "class": e.classification, "origin_batch_id": e.origin_batch_id,
                      "batches": sorted(b.batch_id for b in e.batches)}
    if entity_type == "inspection":
        e = db.get(Inspection, entity_id)
        return e and {"number": e.inspection_number, "stage": e.stage, "batch_id": e.batch_id, "mo_id": e.mo_id,
                      "template_id": e.template_id,
                      "results": sorted([r.parameter_id, None if r.value is None else _n(r.value), bool(r.passed)] for r in e.results)}
    if entity_type == "document_version":
        v = db.get(DocumentVersion, entity_id)
        d = db.get(Document, v.document_id) if v else None
        return v and {"document": d.doc_number if d else None, "version": v.version_no, "file_sha256": v.sha256, "file_name": v.file_name}
    return None


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _when(dt: datetime) -> str:
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # stored as UTC; SQLite hands back a naive value
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _payload(s: ElectronicSignature) -> str:
    return json.dumps({"user": s.user_id, "name": s.signer_name, "code": s.employee_code, "designation": s.designation,
                       "department": s.department, "meaning": s.meaning, "type": s.entity_type, "id": s.entity_id,
                       "label": s.entity_label, "comment": s.comment, "content": s.content_hash, "at": _when(s.signed_at)},
                      sort_keys=True, separators=(",", ":"))


def _link(prev: str, payload: str) -> str:
    return hashlib.sha256(f"{prev}|{payload}".encode()).hexdigest()


def manifest(s: ElectronicSignature) -> str:
    """The human-readable signature manifestation: meaning, printed name, date and time."""
    who = f"{s.signer_name} ({s.employee_code}{', ' + s.designation if s.designation else ''})"
    return f"{s.meaning} - {who} - {_when(s.signed_at)[:19].replace('T', ' ')} UTC"


# ------------------------------------------------------------------ signing
def _failed_attempt(user: User, entity_type: str, entity_id: int, reason: str) -> None:
    """Record a refused signature attempt in its own transaction (the caller's transaction is rolled back by the error)."""
    from app.db.session import SessionLocal
    try:
        with SessionLocal() as db2:
            db2.add(AuditLog(user_id=user.id, action="sign_failed", entity=entity_type, entity_id=str(entity_id), new_values={"reason": reason}))
            db2.commit()
    except Exception:  # never let logging hide the real error
        log.exception("could not record failed signature attempt")


def check_password(user: User, password: str | None, entity_type: str, entity_id: int) -> None:
    if not password:
        raise HTTPException(400, "Electronic signature required: enter your password to sign")
    guard.check_lock(user.email)  # 429 while the account is locked
    if not verify_password(password, user.hashed_password):
        guard.register_failure(user.email)  # signing attempts count towards the same lockout as sign-in
        _failed_attempt(user, entity_type, entity_id, "incorrect password")
        raise HTTPException(403, "Signature not applied: incorrect password")
    guard.register_success(user.email)


def sign(db: Session, user: User, *, password: str | None, entity_type: str, entity_id: int, meaning: str,
         label: str | None = None, comment: str | None = None, verified: bool = False) -> ElectronicSignature:
    """verified=True means the caller already ran check_password (done before any database write, see approvals.decide)."""
    if not verified:
        check_password(user, password, entity_type, entity_id)
    content = content_of(db, entity_type, entity_id)
    if content is None:
        raise HTTPException(404, "The record to sign was not found")
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(7654321)"))  # one writer at a time keeps the chain linear
    prev = db.scalar(select(ElectronicSignature.signature_hash).order_by(ElectronicSignature.id.desc()).limit(1)) or GENESIS
    sig = ElectronicSignature(user_id=user.id, signer_name=user.full_name, employee_code=user.employee_code,
                              designation=user.designation, department=user.department.name if user.department else None,
                              meaning=meaning[:150], entity_type=entity_type, entity_id=entity_id, entity_label=(label or None) and label[:80],
                              comment=(comment or "").strip()[:300] or None, content_hash=content_hash(content),
                              signed_at=datetime.now(timezone.utc), prev_hash=prev, signature_hash="")
    sig.signature_hash = _link(prev, _payload(sig))
    db.add(sig)
    db.flush()
    audit(db, user, "sign", entity_type, entity_id, new={"signature_id": sig.id, "meaning": sig.meaning, "content": sig.content_hash[:16]})
    return sig


# ------------------------------------------------------------------ verification
def verify(db: Session) -> dict:
    """Recompute the whole chain and compare each signed record with its content now."""
    rows = list(db.scalars(select(ElectronicSignature).order_by(ElectronicSignature.id)))
    prev, bad, changed, gone = GENESIS, [], [], []
    for r in rows:
        if r.prev_hash != prev:
            bad.append({"id": r.id, "reason": "the chain does not continue from the previous signature (a signature was removed or altered)"})
        elif _link(prev, _payload(r)) != r.signature_hash:
            bad.append({"id": r.id, "reason": "the signature's contents do not match its hash (it was altered)"})
        prev = r.signature_hash
        c = content_of(db, r.entity_type, r.entity_id)
        if c is None:
            gone.append(r.id)
        elif content_hash(c) != r.content_hash:
            changed.append(r.id)
    return {"total": len(rows), "chain_intact": not bad, "chain_problems": bad, "record_changed_since_signing": changed,
            "record_missing": gone, "ok": not bad and not changed and not gone}
