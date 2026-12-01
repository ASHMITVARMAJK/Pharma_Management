"""Employee qualification records. Records are never deleted (data integrity); a wrong entry is corrected by editing,
which is audited with old and new values."""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import audit, current_user, snapshot
from app.api.routes import commit
from app.db.session import get_db
from app.models import Qualification, User

router = APIRouter(prefix="/api/qualifications", tags=["qualifications"])
KINDS = "^(Education|Certification|Authorisation|Skill)$"
FIELDS = ["user_id", "kind", "title", "issuing_body", "reference_no", "obtained_date", "expiry_date", "notes"]
WARN_DAYS = 60


class QualIn(BaseModel):
    user_id: int | None = None  # omitted = for yourself
    kind: str = Field(pattern=KINDS)
    title: str = Field(min_length=2, max_length=200)
    issuing_body: str | None = Field(default=None, max_length=150)
    reference_no: str | None = Field(default=None, max_length=80)
    obtained_date: date | None = None
    expiry_date: date | None = None
    notes: str | None = Field(default=None, max_length=300)


def _can_manage(u: User) -> bool:
    return u.is_superuser or "qual:write" in u.permission_codes


def _can_view_all(u: User) -> bool:
    return _can_manage(u) or "qual:read" in u.permission_codes


def _out(db, q: Qualification):
    today = date.today()
    validity = "no expiry" if not q.expiry_date else "expired" if q.expiry_date < today else \
        "expiring soon" if q.expiry_date <= today + timedelta(days=WARN_DAYS) else "valid"
    who = db.get(User, q.user_id)
    ver = db.get(User, q.verified_by) if q.verified_by else None
    return {"id": q.id, "user_id": q.user_id, "employee": who.full_name, "employee_code": who.employee_code,
            "kind": q.kind, "title": q.title, "issuing_body": q.issuing_body, "reference_no": q.reference_no,
            "obtained_date": q.obtained_date, "expiry_date": q.expiry_date, "validity": validity, "notes": q.notes,
            "verified": q.verified_by is not None, "verified_by_name": ver.full_name if ver else None,
            "verified_at": q.verified_at, "created_at": q.created_at}


@router.get("")
def list_qualifications(user_id: int | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Everyone sees their own; `qual:read` / `qual:write` holders see all (optionally one employee)."""
    stmt = select(Qualification).order_by(Qualification.id.desc())
    if _can_view_all(u):
        if user_id:
            stmt = stmt.where(Qualification.user_id == user_id)
    else:
        stmt = stmt.where(Qualification.user_id == u.id)
    return [_out(db, q) for q in db.scalars(stmt)]


def _check(db, body: QualIn, u: User) -> int:
    target = body.user_id or u.id
    if target != u.id and not _can_manage(u):
        raise HTTPException(403, "Missing permission: qual:write (needed to record qualifications for other employees)")
    t = db.get(User, target)
    if not t or not t.is_active:
        raise HTTPException(400, "Unknown or inactive employee")
    if body.obtained_date and body.expiry_date and body.expiry_date < body.obtained_date:
        raise HTTPException(400, "Expiry date is before the date obtained")
    return target


@router.post("")
def add_qualification(body: QualIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    target = _check(db, body, u)
    q = Qualification(**{**body.model_dump(), "user_id": target}, recorded_by=u.id)
    db.add(q)
    db.flush()
    audit(db, u, "create", "qualification", q.id, new=snapshot(q, FIELDS))
    commit(db)
    return _out(db, q)


@router.put("/{qid}")
def edit_qualification(qid: int, body: QualIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    q = db.get(Qualification, qid)
    if not q or (q.user_id != u.id and not _can_manage(u)):
        raise HTTPException(404, "Qualification not found")
    if q.verified_by and not _can_manage(u):
        raise HTTPException(403, "A verified qualification can only be changed by a user with qual:write")
    if body.user_id and body.user_id != q.user_id:
        raise HTTPException(400, "A qualification cannot be moved to another employee")
    _check(db, body.model_copy(update={"user_id": q.user_id}), u)
    old = snapshot(q, FIELDS)
    for k, v in body.model_dump(exclude={"user_id"}).items():
        setattr(q, k, v)
    q.verified_by = q.verified_at = None  # any change needs re-verification
    audit(db, u, "update", "qualification", q.id, old=old, new=snapshot(q, FIELDS))
    commit(db)
    return _out(db, q)


@router.post("/{qid}/verify")
def verify_qualification(qid: int, db: Session = Depends(get_db), u: User = Depends(current_user)):
    if not _can_manage(u):
        raise HTTPException(403, "Missing permission: qual:write")
    q = db.get(Qualification, qid)
    if not q:
        raise HTTPException(404, "Qualification not found")
    if q.user_id == u.id and not u.is_superuser:
        raise HTTPException(403, "Segregation of duties: you cannot verify your own qualification")
    q.verified_by, q.verified_at = u.id, datetime.now(timezone.utc)
    audit(db, u, "verify", "qualification", q.id, new={"employee_id": q.user_id, "title": q.title})
    commit(db)
    return _out(db, q)
