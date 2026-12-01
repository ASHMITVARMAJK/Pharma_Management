"""Extended dashboard: PO summary, supplier information, warehouse inventory, department-wise summaries.
Every section is only included when the viewer holds the matching read permission."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.planning_routes import dept_all, list_plans
from app.api.supplier_routes import EXPIRY_WARN_DAYS, supplier_performance
from app.db.session import get_db
from app.models import (Department, Deviation, DispatchOrder, Document, Inspection, InventoryTransaction, ManufacturingOrder,
                        MaterialBatch, ProductionPlan, PurchaseOrder, Qualification, Recall, Requisition, Supplier,
                        SupplierDocument, User, Warehouse)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/overview")
def overview(db: Session = Depends(get_db), u: User = Depends(current_user)):
    can = lambda p: u.is_superuser or p in u.permission_codes
    today, soon = date.today(), date.today() + timedelta(days=EXPIRY_WARN_DAYS)
    out: dict = {}

    if can("po:read"):
        by_status = {st: n for st, n in db.execute(select(PurchaseOrder.status, func.count()).group_by(PurchaseOrder.status))}
        committed = 0.0
        for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status.in_(("approved", "partially_received", "received")))):
            committed += sum(i.quantity * i.unit_price for i in po.items)
        out["purchase_orders"] = {"by_status": by_status, "pending_approval": by_status.get("pending_approval", 0),
                                  "committed_value": round(committed, 2),
                                  "overdue": db.scalar(select(func.count()).select_from(PurchaseOrder).where(
                                      PurchaseOrder.status.in_(("approved", "partially_received")),
                                      PurchaseOrder.expected_date < today)) or 0}

    if can("pr:read"):
        stmt = select(Requisition)
        rows = [r for r in db.scalars(stmt) if dept_all(u) or r.department_id == u.department_id or r.requested_by == u.id]
        by = {}
        for r in rows:
            by[r.status] = by.get(r.status, 0) + 1
        out["requisitions"] = {"by_status": by, "pending_approval": by.get("pending_approval", 0),
                               "awaiting_conversion": by.get("approved", 0)}

    if can("supplier:read"):
        sups = list(db.scalars(select(Supplier).where(Supplier.is_active.is_(True))))
        scored = sorted(({"name": s.name, "code": s.code, **supplier_performance(db, s.id)} for s in sups),
                        key=lambda r: (r["score"] is None, -(r["score"] or 0)))
        out["suppliers"] = {
            "active": len(sups),
            "documents_expiring": db.scalar(select(func.count()).select_from(SupplierDocument).where(
                SupplierDocument.expiry_date.is_not(None), SupplierDocument.expiry_date <= soon)) or 0,
            "ranking": [{"name": r["name"], "code": r["code"], "score": r["score"], "on_time_pct": r["on_time_pct"],
                         "rejection_pct": r["rejection_pct"], "orders": r["orders"]} for r in scored[:8]]}

    if can("inventory:read"):
        rows = []
        for w in db.scalars(select(Warehouse).order_by(Warehouse.code)):
            b = list(db.scalars(select(MaterialBatch).where(MaterialBatch.warehouse_id == w.id, MaterialBatch.quantity > 0)))
            rows.append({"warehouse": f"{w.code} {w.name}", "batches": len(b), "materials": len({x.material_id for x in b}),
                         "released": sum(x.status == "released" for x in b), "quarantine": sum(x.status == "quarantine" for x in b),
                         "rejected": sum(x.status == "rejected" for x in b), "recalled": sum(x.status == "recalled" for x in b),
                         "near_expiry": sum(1 for x in b if x.expiry_date and today < x.expiry_date <= today + timedelta(days=90)),
                         "expired": sum(1 for x in b if x.expiry_date and x.expiry_date <= today)})
        out["warehouse_stock"] = rows

    if can("production:read"):
        plans = list_plans(None, None, db, u)
        out["plans"] = {"active": sum(p["status"] in ("draft", "approved", "ordered") for p in plans),
                        "delayed": sum(p["delayed"] for p in plans), "awaiting_approval": sum(p["status"] == "draft" for p in plans)}

    if can("user:read") or dept_all(u):
        open_pr = {d: n for d, n in db.execute(select(Requisition.department_id, func.count()).where(
            Requisition.status.in_(("draft", "pending_approval", "approved"))).group_by(Requisition.department_id))}
        open_plan = {d: n for d, n in db.execute(select(ProductionPlan.department_id, func.count()).where(
            ProductionPlan.status.in_(("draft", "approved", "ordered"))).group_by(ProductionPlan.department_id))}
        docs = {d: n for d, n in db.execute(select(Document.department_id, func.count()).group_by(Document.department_id))}
        emps = {d: n for d, n in db.execute(select(User.department_id, func.count()).where(User.is_active.is_(True)).group_by(User.department_id))}
        out["departments"] = [{"department": d.name, "employees": emps.get(d.id, 0), "open_requisitions": open_pr.get(d.id, 0),
                               "open_plans": open_plan.get(d.id, 0), "documents": docs.get(d.id, 0)}
                              for d in db.scalars(select(Department).order_by(Department.name))]

    if can("recall:read"):
        open_r = [r for r in db.scalars(select(Recall).where(Recall.status.in_(("pending_approval", "in_progress"))))]
        out["recalls"] = {
            "in_progress": sum(r.status == "in_progress" for r in open_r), "awaiting_approval": sum(r.status == "pending_approval" for r in open_r),
            "customers_to_notify": sum(1 for r in open_r if r.status == "in_progress" for c in r.customers if c.status == "pending"),
            "outstanding_qty": round(sum(max(s.shipped_qty - s.returned_qty - s.destroyed_qty - s.unrecoverable_qty, 0) for r in open_r
                                         if r.status == "in_progress" for c in r.customers for s in c.shipments), 3)}

    if can("docs:read"):
        out["regulatory"] = {"expiring": db.scalar(select(func.count()).select_from(Document).where(
            Document.valid_until.is_not(None), Document.valid_until <= soon)) or 0}

    if can("qual:read") or can("qual:write"):
        out["qualifications"] = {
            "expired": db.scalar(select(func.count()).select_from(Qualification).where(Qualification.expiry_date < today)) or 0,
            "expiring": db.scalar(select(func.count()).select_from(Qualification).where(
                Qualification.expiry_date >= today, Qualification.expiry_date <= soon)) or 0,
            "unverified": db.scalar(select(func.count()).select_from(Qualification).where(Qualification.verified_by.is_(None))) or 0}
    return out


def _month_keys(n: int) -> list[str]:
    today, out = date.today(), []
    y, m = today.year, today.month
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


@router.get("/trends")
def trends(months: int = 6, db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Month-by-month figures for the dashboard charts (last `months` months incl. the current one).
    Each section is only included when the viewer holds the matching read permission."""
    can = lambda p: u.is_superuser or p in u.permission_codes
    months = max(1, min(months, 24))
    keys = _month_keys(months)
    start = datetime(int(keys[0][:4]), int(keys[0][5:]), 1)
    ym = lambda dt: f"{dt.year:04d}-{dt.month:02d}" if dt else None
    zero = lambda **f: {k: dict(month=k, **f) for k in keys}
    out: dict = {"months": keys}

    if can("production:read"):
        rows = zero(orders=0, produced=0.0, rejected=0.0, reworked=0.0)
        for mo in db.scalars(select(ManufacturingOrder).where(ManufacturingOrder.status == "completed",
                                                              ManufacturingOrder.completed_at >= start)):
            r = rows.get(ym(mo.completed_at))
            if r:
                r["orders"] += 1
                r["produced"] += float(mo.quantity_produced or 0)
                r["rejected"] += float(mo.quantity_rejected or 0)
                r["reworked"] += float(mo.quantity_reworked or 0)
        out["production"] = list(rows.values())

    if can("quality:read"):
        rows = zero(approved=0, rejected=0, deviations=0, pass_rate=None)
        for i in db.scalars(select(Inspection).where(Inspection.status.in_(("approved", "rejected")), Inspection.decided_at >= start)):
            r = rows.get(ym(i.decided_at))
            if r:
                r[i.status] += 1
        for d in db.scalars(select(Deviation).where(Deviation.created_at >= start)):
            r = rows.get(ym(d.created_at))
            if r:
                r["deviations"] += 1
        for r in rows.values():
            total = r["approved"] + r["rejected"]
            r["pass_rate"] = round(100 * r["approved"] / total, 1) if total else None
        out["quality"] = list(rows.values())

    if can("dispatch:read"):
        rows = zero(shipments=0, units=0.0)
        for d in db.scalars(select(DispatchOrder).where(DispatchOrder.dispatched_at >= start)):
            r = rows.get(ym(d.dispatched_at))
            if r:
                r["shipments"] += 1
                r["units"] += sum(float(i.quantity) for i in d.items)
        out["dispatch"] = list(rows.values())

    if can("po:read"):
        rows = zero(orders=0, value=0.0)
        for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.created_at >= start,
                                                         PurchaseOrder.status.notin_(("cancelled", "rejected")))):
            r = rows.get(ym(po.created_at))
            if r:
                r["orders"] += 1
                r["value"] += sum(i.quantity * i.unit_price for i in po.items)
        for r in rows.values():
            r["value"] = round(r["value"], 2)
        out["procurement"] = list(rows.values())

    if can("inventory:read"):
        rows = zero(receipts=0, issues=0, adjustments=0, transfers=0)
        kind = {"receipt": "receipts", "issue": "issues", "adjustment": "adjustments", "transfer": "transfers"}
        for t in db.scalars(select(InventoryTransaction).where(InventoryTransaction.created_at >= start,
                                                               InventoryTransaction.type.in_(tuple(kind)))):
            r = rows.get(ym(t.created_at))
            if r:
                r[kind[t.type]] += 1
        out["inventory"] = list(rows.values())
    return out
