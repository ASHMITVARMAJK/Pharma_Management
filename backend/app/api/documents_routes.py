import hashlib
import re
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import esign
from app.api.deps import audit, current_user, require
from app.api.routes import commit
from app.core.config import settings
from app.db.session import get_db
from app.models import Department, Document, DocumentVersion, TrainingRecord, User

router = APIRouter(prefix="/api/documents", tags=["documents"])
CATEGORIES = {"SOP", "Manufacturing", "Quality", "Regulatory", "Inspection", "Training", "Other"}
# extension -> predicate on the first bytes (cheap content sniffing; extension alone is not trusted)
MAGIC = {
    ".pdf": lambda h: h.startswith(b"%PDF"),
    ".docx": lambda h: h.startswith(b"PK"), ".xlsx": lambda h: h.startswith(b"PK"),
    ".png": lambda h: h.startswith(b"\x89PNG"),
    ".jpg": lambda h: h.startswith(b"\xff\xd8"), ".jpeg": lambda h: h.startswith(b"\xff\xd8"),
    ".doc": lambda h: h.startswith(b"\xd0\xcf\x11\xe0"), ".xls": lambda h: h.startswith(b"\xd0\xcf\x11\xe0"),
    ".txt": lambda h: b"\x00" not in h, ".csv": lambda h: b"\x00" not in h,
}
CHUNK = 1024 * 256


def _upload_dir() -> Path:
    p = Path(settings.UPLOAD_DIR)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _safe_name(name: str) -> str:
    base = Path(name or "file").name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .") or "file"
    return base[:150]


async def _store(file: UploadFile) -> dict:
    name = _safe_name(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in MAGIC:
        raise HTTPException(400, f"File type '{ext or 'none'}' is not allowed. Allowed: {', '.join(sorted(MAGIC))}")
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    stored = uuid.uuid4().hex + ext
    path = _upload_dir() / stored
    h, size, head = hashlib.sha256(), 0, b""
    try:
        with open(path, "wb") as out:
            while chunk := await file.read(CHUNK):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"File is larger than {settings.MAX_UPLOAD_MB} MB")
                h.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(400, "File is empty")
        if not MAGIC[ext](head):
            raise HTTPException(400, f"File content does not match its '{ext}' extension")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"file_name": name, "stored_name": stored, "content_type": file.content_type or "application/octet-stream",
            "size": size, "sha256": h.hexdigest()}


def _can_see(doc: Document, user: User) -> bool:
    return doc.confidentiality != "restricted" or user.is_superuser or "docs:restricted" in user.permission_codes


def _is_reviewer(user: User) -> bool:
    return user.is_superuser or "docs:approve" in user.permission_codes


def _names(db) -> dict[int, str]:
    return {i: n for i, n in db.execute(select(User.id, User.full_name))}


def _ver_out(v: DocumentVersion, names: dict):
    return {"uploaded_by_name": names.get(v.uploaded_by), "reviewed_by_name": names.get(v.reviewed_by), "id": v.id, "version_no": v.version_no, "file_name": v.file_name, "size": v.size, "sha256": v.sha256,
            "status": v.status, "change_summary": v.change_summary, "uploaded_by": v.uploaded_by, "uploaded_at": v.uploaded_at,
            "reviewed_by": v.reviewed_by, "reviewed_at": v.reviewed_at, "review_comment": v.review_comment,
            "effective_date": v.effective_date}


def _out(d: Document, user: User, db, names: dict | None = None):
    names = names if names is not None else _names(db)
    current = next((v for v in reversed(d.versions) if v.status == "approved"), None)
    visible = [v for v in d.versions if v.status in ("approved", "superseded") or v.uploaded_by == user.id or _is_reviewer(user)]
    return {"id": d.id, "doc_number": d.doc_number, "title": d.title, "category": d.category, "department_id": d.department_id,
            "confidentiality": d.confidentiality, "description": d.description, "created_by": d.created_by,
            "authority": d.authority, "reference_no": d.reference_no, "valid_until": d.valid_until,
            "created_at": d.created_at, "current_version": _ver_out(current, names) if current else None,
            "open_version": next((_ver_out(v, names) for v in d.versions if v.status in ("draft", "in_review")
                                  and (v.uploaded_by == user.id or _is_reviewer(user))), None),
            "versions": [_ver_out(v, names) for v in visible]}


def _doc(db, user, did) -> Document:
    d = db.get(Document, did)
    if not d or not _can_see(d, user):
        raise HTTPException(404, "Document not found")  # restricted docs are indistinguishable from missing ones
    return d


@router.get("")
def list_documents(q: str | None = None, category: str | None = None, department_id: int | None = None,
                   db: Session = Depends(get_db), u: User = Depends(require("docs:read"))):
    stmt = select(Document).order_by(Document.id.desc())
    if department_id:
        stmt = stmt.where(Document.department_id == department_id)
    if category:
        stmt = stmt.where(Document.category == category)
    if q:
        stmt = stmt.where(Document.title.ilike(f"%{q}%") | Document.doc_number.ilike(f"%{q}%"))
    names = _names(db)
    return [_out(d, u, db, names) for d in db.scalars(stmt) if _can_see(d, u)]


@router.post("")
async def create_document(title: str = Form(...), category: str = Form(...), confidentiality: str = Form("general"),
                          department_id: int | None = Form(None), description: str | None = Form(None),
                          change_summary: str | None = Form(None), authority: str | None = Form(None),
                          reference_no: str | None = Form(None), valid_until: date | None = Form(None),
                          file: UploadFile = File(...),
                          db: Session = Depends(get_db), u: User = Depends(require("docs:write"))):
    if category not in CATEGORIES:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(CATEGORIES))}")
    if confidentiality not in ("general", "restricted"):
        raise HTTPException(400, "Confidentiality must be 'general' or 'restricted'")
    if department_id and not db.get(Department, department_id):
        raise HTTPException(400, "Unknown department")
    meta = await _store(file)
    d = Document(title=title, category=category, confidentiality=confidentiality, department_id=department_id,
                 description=description, created_by=u.id, authority=authority or None,
                 reference_no=reference_no or None, valid_until=valid_until,
                 versions=[DocumentVersion(version_no=1, uploaded_by=u.id, change_summary=change_summary or "Initial version", **meta)])
    db.add(d)
    db.flush()
    d.doc_number = f"{'SOP' if category == 'SOP' else 'DOC'}-{datetime.now().year}-{d.id:04d}"
    audit(db, u, "create", "document", d.id, new={"doc_number": d.doc_number, "title": title, "category": category,
                                                  "confidentiality": confidentiality, "sha256": meta["sha256"],
                                                  "authority": authority, "reference_no": reference_no,
                                                  "valid_until": str(valid_until) if valid_until else None})
    commit(db)
    return _out(d, u, db)


@router.post("/{did}/versions")
async def upload_version(did: int, change_summary: str = Form(...), file: UploadFile = File(...),
                         db: Session = Depends(get_db), u: User = Depends(require("docs:write"))):
    d = _doc(db, u, did)
    if any(v.status in ("draft", "in_review") for v in d.versions):
        raise HTTPException(409, "This document already has a version in draft / review. Finish or reject it first.")
    meta = await _store(file)
    v = DocumentVersion(document_id=d.id, version_no=max(x.version_no for x in d.versions) + 1, uploaded_by=u.id,
                        change_summary=change_summary, **meta)
    d.versions.append(v)
    db.flush()
    audit(db, u, "create", "document_version", v.id, new={"document": d.doc_number, "version": v.version_no, "sha256": v.sha256})
    commit(db)
    return _out(d, u, db)


def _version(db, user, vid):
    v = db.get(DocumentVersion, vid)
    if not v:
        raise HTTPException(404, "Version not found")
    return v, _doc(db, user, v.document_id)


@router.post("/versions/{vid}/submit")
def submit(vid: int, db: Session = Depends(get_db), u: User = Depends(require("docs:write"))):
    v, d = _version(db, u, vid)
    if v.status != "draft":
        raise HTTPException(409, f"Only draft versions can be submitted (current: {v.status})")
    if v.uploaded_by != u.id and not u.is_superuser:
        raise HTTPException(403, "Only the uploader can submit this version")
    v.status = "in_review"
    audit(db, u, "update", "document_version", v.id, old={"status": "draft"}, new={"status": "in_review"})
    commit(db)
    return _out(d, u, db)


class Review(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    comment: str | None = None
    effective_date: date | None = None
    password: str | None = Field(default=None, max_length=200)  # electronic signature (required when the policy is on)


@router.post("/versions/{vid}/review")
def review(vid: int, body: Review, db: Session = Depends(get_db), u: User = Depends(require("docs:approve"))):
    v, d = _version(db, u, vid)
    if v.status != "in_review":
        raise HTTPException(409, f"Only versions in review can be decided (current: {v.status})")
    if v.uploaded_by == u.id and not u.is_superuser:
        raise HTTPException(403, "Segregation of duties: you cannot approve a version you uploaded")
    if body.decision == "rejected" and not (body.comment or "").strip():
        raise HTTPException(400, "A comment is required when rejecting")
    if esign.required(db, "document") or body.password:
        esign.sign(db, u, password=body.password, entity_type="document_version", entity_id=v.id, label=f"{d.doc_number} v{v.version_no}",
                   comment=body.comment, meaning="Approved for use" if body.decision == "approved" else "Rejected")
    if body.decision == "approved":
        for old in d.versions:
            if old.status == "approved":
                old.status = "superseded"
                audit(db, u, "update", "document_version", old.id, old={"status": "approved"}, new={"status": "superseded"})
        v.effective_date = body.effective_date or date.today()
    v.status, v.reviewed_by, v.reviewed_at, v.review_comment = body.decision, u.id, datetime.now(timezone.utc), body.comment
    audit(db, u, body.decision, "document_version", v.id, old={"status": "in_review"},
          new={"status": v.status, "document": d.doc_number, "version": v.version_no, "comment": body.comment})
    commit(db)
    return _out(d, u, db)


@router.get("/versions/{vid}/download")
def download(vid: int, db: Session = Depends(get_db), u: User = Depends(require("docs:read"))):
    v, d = _version(db, u, vid)
    if v.status not in ("approved", "superseded") and v.uploaded_by != u.id and not _is_reviewer(u):
        raise HTTPException(403, "This version is not released yet")
    path = _upload_dir() / v.stored_name
    if not path.exists():
        raise HTTPException(410, "Stored file is missing")
    audit(db, u, "download", "document_version", v.id, new={"document": d.doc_number, "version": v.version_no})
    commit(db)
    return FileResponse(path, filename=v.file_name, media_type="application/octet-stream")  # always a download, never rendered inline


# ---------- Training records ----------
def _current(d: Document) -> DocumentVersion:
    cur = next((v for v in reversed(d.versions) if v.status == "approved"), None)
    if not cur:
        raise HTTPException(409, "This document has no approved version yet")
    return cur


def _train(db, d, target: User, recorder: User, notes):
    cur = _current(d)
    existing = db.scalar(select(TrainingRecord).where(TrainingRecord.user_id == target.id, TrainingRecord.version_id == cur.id))
    if existing:
        raise HTTPException(409, "Training on the current version is already recorded")
    t = TrainingRecord(user_id=target.id, document_id=d.id, version_id=cur.id, recorded_by=recorder.id, notes=notes)
    db.add(t)
    db.flush()
    audit(db, recorder, "create", "training_record", t.id, new={"user": target.employee_code, "document": d.doc_number, "version": cur.version_no})
    commit(db)
    return {"id": t.id, "user_id": target.id, "document_id": d.id, "version_no": cur.version_no, "trained_at": t.trained_at}


class TrainIn(BaseModel):
    user_id: int
    notes: str | None = None


@router.post("/{did}/acknowledge")
def acknowledge(did: int, body: esign.SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(require("docs:read"))):
    d = _doc(db, u, did)
    if esign.required(db, "training") or (body and body.password):  # "read and understood" signed by the reader
        cur = _current(d)
        esign.sign(db, u, password=body.password if body else None, entity_type="document_version", entity_id=cur.id,
                   label=f"{d.doc_number} v{cur.version_no}", meaning="Read and understood")
    return _train(db, d, u, u, "Self-acknowledged")


@router.post("/{did}/training")
def record_training(did: int, body: TrainIn, db: Session = Depends(get_db), u: User = Depends(require("docs:write"))):
    target = db.get(User, body.user_id)
    if not target or not target.is_active:
        raise HTTPException(400, "Unknown or inactive employee")
    return _train(db, _doc(db, u, did), target, u, body.notes)


@router.get("/{did}/training-status")
def training_status(did: int, db: Session = Depends(get_db), u: User = Depends(require("docs:write"))):
    d = _doc(db, u, did)
    cur = _current(d)
    done = {t.user_id: t for t in db.scalars(select(TrainingRecord).where(TrainingRecord.version_id == cur.id))}
    return {"document": d.doc_number, "version_no": cur.version_no,
            "employees": [{"user_id": x.id, "name": x.full_name, "employee_code": x.employee_code,
                           "trained": x.id in done, "trained_at": done[x.id].trained_at if x.id in done else None}
                          for x in db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name))]}


@router.get("/training/me")
def my_training(db: Session = Depends(get_db), u: User = Depends(current_user)):
    rows = db.scalars(select(TrainingRecord).where(TrainingRecord.user_id == u.id).order_by(TrainingRecord.id.desc())).all()
    out = []
    for t in rows:
        d, v = db.get(Document, t.document_id), db.get(DocumentVersion, t.version_id)
        out.append({"document": d.doc_number, "title": d.title, "version_no": v.version_no, "trained_at": t.trained_at})
    return out
