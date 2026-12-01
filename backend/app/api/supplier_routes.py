"""Supplier performance (computed from real PO / goods-receipt / QC data) and supplier documents (licences, certificates)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import audit, require
from app.api.documents_routes import _store, _upload_dir
from app.api.routes import commit
from app.db.session import get_db
from app.models import GoodsReceipt, MaterialBatch, PurchaseOrder, Supplier, SupplierDocument, User

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])
DOC_TYPES = {"Licence", "GMP Certificate", "Quality Agreement", "Audit Report", "Invoice", "Other"}
EXPIRY_WARN_DAYS = 60


def supplier_performance(db: Session, sid: int) -> dict:
    """Metrics are None when there is no data yet (never shown as a misleading 0 %).
    on_time: fully received POs that had a promised date - last receipt on/before that date.
    fill_rate: quantity received / quantity ordered on received or partially received POs.
    rejection_rate: QC-rejected batches / batches that already have a QC decision (released or rejected)."""
    pos = db.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == sid,
                                                 PurchaseOrder.status.in_(("approved", "partially_received", "received")))).all()
    last_receipt = {pid: ts for pid, ts in db.execute(
        select(GoodsReceipt.po_id, func.max(GoodsReceipt.received_at))
        .where(GoodsReceipt.po_id.in_([p.id for p in pos] or [0])).group_by(GoodsReceipt.po_id))}
    timed = [p for p in pos if p.status == "received" and p.expected_date and last_receipt.get(p.id)]
    on_time = sum(1 for p in timed if last_receipt[p.id].date() <= p.expected_date)
    rec = [p for p in pos if p.status in ("partially_received", "received")]
    ordered = sum(i.quantity for p in rec for i in p.items)
    received = sum(i.received_qty for p in rec for i in p.items)
    released = db.scalar(select(func.count()).select_from(MaterialBatch).where(MaterialBatch.supplier_id == sid, MaterialBatch.status == "released")) or 0
    rejected = db.scalar(select(func.count()).select_from(MaterialBatch).where(MaterialBatch.supplier_id == sid, MaterialBatch.status == "rejected")) or 0
    on_time_rate = on_time / len(timed) if timed else None
    fill_rate = min(received / ordered, 1) if ordered else None
    rej_rate = rejected / (released + rejected) if (released + rejected) else None
    parts = [(0.4, on_time_rate), (0.2, fill_rate), (0.4, None if rej_rate is None else 1 - rej_rate)]
    have = [(w, v) for w, v in parts if v is not None]
    score = round(100 * sum(w * v for w, v in have) / sum(w for w, _ in have), 1) if have else None
    pct = lambda v: None if v is None else round(v * 100, 1)
    return {"supplier_id": sid, "orders": len(pos), "orders_received": sum(1 for p in pos if p.status == "received"),
            "on_time_evaluated": len(timed), "on_time_pct": pct(on_time_rate), "fill_rate_pct": pct(fill_rate),
            "batches_released": released, "batches_rejected": rejected, "rejection_pct": pct(rej_rate), "score": score}


def _doc_out(d: SupplierDocument, names: dict):
    today = date.today()
    status = "no expiry" if not d.expiry_date else "expired" if d.expiry_date < today else \
        "expiring soon" if d.expiry_date <= today + timedelta(days=EXPIRY_WARN_DAYS) else "valid"
    return {"id": d.id, "supplier_id": d.supplier_id, "doc_type": d.doc_type, "title": d.title, "reference_no": d.reference_no,
            "issued_date": d.issued_date, "expiry_date": d.expiry_date, "validity": status, "file_name": d.file_name,
            "size": d.size, "sha256": d.sha256, "uploaded_by_name": names.get(d.uploaded_by), "uploaded_at": d.uploaded_at}


@router.get("/performance")
def all_performance(db: Session = Depends(get_db), _: User = Depends(require("supplier:read"))):
    out = []
    today = date.today()
    for s in db.scalars(select(Supplier).order_by(Supplier.name)):
        bad = db.scalar(select(func.count()).select_from(SupplierDocument).where(
            SupplierDocument.supplier_id == s.id, SupplierDocument.expiry_date.is_not(None),
            SupplierDocument.expiry_date <= today + timedelta(days=EXPIRY_WARN_DAYS))) or 0
        out.append({**supplier_performance(db, s.id), "code": s.code, "name": s.name, "is_active": s.is_active,
                    "documents_expiring": bad})
    return out


@router.get("/{sid}/performance")
def one_performance(sid: int, db: Session = Depends(get_db), _: User = Depends(require("supplier:read"))):
    if not db.get(Supplier, sid):
        raise HTTPException(404, "Supplier not found")
    return supplier_performance(db, sid)


@router.get("/{sid}/documents")
def list_supplier_documents(sid: int, db: Session = Depends(get_db), _: User = Depends(require("supplier:read"))):
    if not db.get(Supplier, sid):
        raise HTTPException(404, "Supplier not found")
    names = {i: n for i, n in db.execute(select(User.id, User.full_name))}
    return [_doc_out(d, names) for d in db.scalars(select(SupplierDocument).where(SupplierDocument.supplier_id == sid)
                                                   .order_by(SupplierDocument.id.desc()))]


@router.post("/{sid}/documents")
async def add_supplier_document(sid: int, doc_type: str = Form(...), title: str = Form(...),
                                reference_no: str | None = Form(None), issued_date: date | None = Form(None),
                                expiry_date: date | None = Form(None), file: UploadFile = File(...),
                                db: Session = Depends(get_db), u: User = Depends(require("supplier:write"))):
    if not db.get(Supplier, sid):
        raise HTTPException(404, "Supplier not found")
    if doc_type not in DOC_TYPES:
        raise HTTPException(400, f"Type must be one of: {', '.join(sorted(DOC_TYPES))}")
    if issued_date and expiry_date and expiry_date < issued_date:
        raise HTTPException(400, "Expiry date is before the issue date")
    meta = await _store(file)
    d = SupplierDocument(supplier_id=sid, doc_type=doc_type, title=title, reference_no=reference_no or None,
                         issued_date=issued_date, expiry_date=expiry_date, uploaded_by=u.id, **meta)
    db.add(d)
    db.flush()
    audit(db, u, "create", "supplier_document", d.id, new={"supplier_id": sid, "type": doc_type, "title": title,
                                                           "expiry_date": str(expiry_date) if expiry_date else None,
                                                           "sha256": meta["sha256"]})
    commit(db)
    return _doc_out(d, {u.id: u.full_name})


@router.get("/documents/{did}/download")
def download_supplier_document(did: int, db: Session = Depends(get_db), u: User = Depends(require("supplier:read"))):
    d = db.get(SupplierDocument, did)
    if not d:
        raise HTTPException(404, "Document not found")
    path = _upload_dir() / d.stored_name
    if not path.exists():
        raise HTTPException(410, "Stored file is missing")
    audit(db, u, "download", "supplier_document", d.id, new={"supplier_id": d.supplier_id})
    commit(db)
    return FileResponse(path, filename=d.file_name, media_type="application/octet-stream")
