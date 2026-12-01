from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Capa, Deviation, Document, DocumentVersion, DispatchOrder, Formulation, Inspection, ManufacturingOrder,
    MaterialBatch, ProductionPlan, PurchaseOrder, Qualification, Requisition, SupplierDocument, TrainingRecord, User,
)
from app.services import get_setting_int


def build_notifications(db: Session, u: User) -> dict:
    """Alerts relevant to this user, computed from live data and their permissions."""
    can = lambda p: u.is_superuser or p in u.permission_codes
    items = []

    def add(sev, cat, msg, link):
        items.append({"severity": sev, "category": cat, "message": msg, "link": link})

    today = date.today()
    cnt = lambda stmt: db.scalar(stmt) or 0
    if can("inventory:read"):
        from app.api.inventory_routes import stock_summary
        days = get_setting_int(db, "near_expiry_days")
        for r in stock_summary(db=db, _=None):
            if r["low_stock"]:
                add("warning", "Low stock", f"{r['code']} {r['name']}: {r['available']:g} {r['unit']} available (reorder level {r['reorder_level']:g})", "/inventory")
        live = MaterialBatch.quantity > 0, MaterialBatch.status != "rejected"
        n_exp = cnt(select(func.count()).select_from(MaterialBatch).where(*live, MaterialBatch.expiry_date <= today))
        n_near = cnt(select(func.count()).select_from(MaterialBatch).where(*live, MaterialBatch.expiry_date > today,
                                                                          MaterialBatch.expiry_date <= today + timedelta(days=days)))
        if n_exp:
            add("critical", "Expired stock", f"{n_exp} batch(es) with stock on hand have expired", "/inventory")
        if n_near:
            add("warning", "Near expiry", f"{n_near} batch(es) expire within {days} days", "/inventory")
    if can("quality:write"):
        pend = len(set(db.scalars(select(MaterialBatch.id).where(MaterialBatch.status == "quarantine", MaterialBatch.quantity > 0)))
                   - set(db.scalars(select(Inspection.batch_id).where(Inspection.status.in_(("pending", "tested")), Inspection.batch_id.is_not(None)))))
        pend and add("info", "Quality", f"{pend} quarantined batch(es) have no inspection yet", "/quality")
    if can("quality:approve"):
        n = cnt(select(func.count()).select_from(Inspection).where(Inspection.status == "tested"))
        n and add("info", "Approval", f"{n} inspection(s) awaiting a release decision", "/quality")
    if can("quality:read"):
        n = cnt(select(func.count()).select_from(MaterialBatch).where(MaterialBatch.status == "rejected", MaterialBatch.quantity > 0))
        n and add("warning", "Quality rejection", f"{n} rejected batch(es) still hold stock - dispose or return to supplier", "/inventory")
        n = cnt(select(func.count()).select_from(Deviation).where(Deviation.status != "closed", Deviation.severity.in_(("major", "critical"))))
        n and add("warning", "Quality", f"{n} open major/critical deviation(s)", "/quality")
        n = cnt(select(func.count()).select_from(Capa).where(Capa.status == "open", Capa.due_date < today))
        n and add("warning", "Quality", f"{n} overdue CAPA(s)", "/quality")
    if can("production:read"):
        n = cnt(select(func.count()).select_from(ManufacturingOrder).where(ManufacturingOrder.status == "in_progress"))
        n and add("info", "Production", f"{n} manufacturing order(s) in progress", "/production")
    if can("dispatch:ship"):
        n = cnt(select(func.count()).select_from(DispatchOrder).where(DispatchOrder.status == "allocated"))
        n and add("info", "Dispatch", f"{n} dispatch order(s) awaiting shipment", "/distribution")
    if can("docs:approve"):
        n = cnt(select(func.count()).select_from(DocumentVersion).where(DocumentVersion.status == "in_review"))
        n and add("info", "Approval", f"{n} document version(s) awaiting review", "/documents")
    if can("docs:read"):
        done = set(db.scalars(select(TrainingRecord.version_id).where(TrainingRecord.user_id == u.id)))
        todo = 0
        for d in db.scalars(select(Document).where(Document.category == "SOP")):
            if d.confidentiality == "restricted" and not can("docs:restricted"):
                continue
            cur = next((v for v in reversed(d.versions) if v.status == "approved"), None)
            todo += 1 if cur and cur.id not in done else 0
        todo and add("info", "Training", f"{todo} SOP(s) need your acknowledgement", "/documents")
    soon = today + timedelta(days=60)
    from app import approvals as _ap
    waiting = _ap.inbox(db, u)
    if waiting:
        kinds = sorted({w["type_label"].lower() for w in waiting})
        add("info", "Approval", f"{len(waiting)} item(s) awaiting your approval ({', '.join(kinds)})", "/approvals")
    if can("recall:read"):
        from app.models import Recall
        for r in db.scalars(select(Recall).where(Recall.status == "in_progress")):
            todo = sum(1 for c in r.customers if c.status == "pending")
            owed = sum(max(s.shipped_qty - s.returned_qty - s.destroyed_qty - s.unrecoverable_qty, 0) for c in r.customers for s in c.shipments)
            add("critical" if r.classification == "I" else "warning", "Recall",
                f"{r.recall_number} (Class {r.classification}) in progress: {todo} customer(s) not yet notified, {owed:g} unit(s) not yet accounted for", "/recalls")
    if can("po:write"):
        n = cnt(select(func.count()).select_from(Requisition).where(Requisition.status == "approved"))
        n and add("info", "Procurement", f"{n} approved requisition(s) waiting to be converted into a purchase order", "/requisitions")
    if can("production:read"):
        n = cnt(select(func.count()).select_from(ProductionPlan).where(
            ProductionPlan.status.in_(("draft", "approved")), ProductionPlan.planned_start < today))
        n and add("warning", "Production", f"{n} production plan(s) are past their start date without a manufacturing order", "/production")
    if can("supplier:read"):
        n = cnt(select(func.count()).select_from(SupplierDocument).where(
            SupplierDocument.expiry_date.is_not(None), SupplierDocument.expiry_date <= soon))
        n and add("warning", "Suppliers", f"{n} supplier document(s) (licences / certificates) expired or expire within 60 days", "/suppliers")
    if can("docs:read"):
        n = cnt(select(func.count()).select_from(Document).where(Document.valid_until.is_not(None), Document.valid_until <= soon))
        n and add("warning", "Regulatory", f"{n} regulatory / inspection record(s) are due or expire within 60 days", "/documents")
    if can("qual:read") or can("qual:write"):
        n = cnt(select(func.count()).select_from(Qualification).where(Qualification.expiry_date.is_not(None), Qualification.expiry_date <= soon))
        n and add("warning", "Qualifications", f"{n} employee qualification(s) expired or expire within 60 days", "/employees")
    else:
        n = cnt(select(func.count()).select_from(Qualification).where(
            Qualification.user_id == u.id, Qualification.expiry_date.is_not(None), Qualification.expiry_date <= soon))
        n and add("warning", "Qualifications", f"{n} of your qualification(s) expired or expire within 60 days", "/account")
    order = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda i: order[i["severity"]])
    return {"count": len(items), "items": items}
