from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.db.session import get_db
from app.services import batch_family, batch_root
from app.models import (
    AuditLog, Customer, Deviation, DispatchItem, DispatchOrder, GoodsReceipt, Inspection, InventoryTransaction,
    ManufacturingOrder, Material, MaterialAllocation, MaterialBatch, PurchaseOrder, StockTransfer, User,
)

router = APIRouter(prefix="/api/trace", tags=["traceability"])


def ref(b: MaterialBatch) -> dict:
    return {"id": b.id, "batch_number": b.batch_number, "material_code": b.material.code, "material_name": b.material.name,
            "unit": b.material.unit, "is_finished_product": b.material.is_finished_product, "status": b.status,
            "quantity": b.quantity, "mfg_date": b.mfg_date, "expiry_date": b.expiry_date,
            "supplier_batch_no": b.supplier_batch_no, "warehouse_id": b.warehouse_id, "location_id": b.location_id,
            "parent_batch_id": b.parent_batch_id}


def receipt_info(db, b: MaterialBatch):
    if not b.grn_id:
        return None
    grn = db.get(GoodsReceipt, b.grn_id)
    po = db.get(PurchaseOrder, grn.po_id)
    return {"grn_number": grn.grn_number, "po_number": po.po_number, "supplier": po.supplier.name,
            "invoice_no": grn.invoice_no, "received_at": grn.received_at, "received_by": grn.received_by}


def dispatches_of(db, batch_ids: list[int]):
    rows = db.execute(
        select(DispatchItem, DispatchOrder, Customer)
        .join(DispatchOrder, DispatchOrder.id == DispatchItem.dispatch_id)
        .join(Customer, Customer.id == DispatchOrder.customer_id)
        .where(DispatchItem.batch_id.in_(batch_ids), DispatchOrder.status.in_(("dispatched", "delivered")))
        .order_by(DispatchOrder.id)).all()
    return [{"dispatch_number": o.dispatch_number, "status": o.status, "customer_id": c.id, "customer": c.name,
             "customer_code": c.code, "batch_id": i.batch_id, "batch_number": i.batch.batch_number, "quantity": i.quantity,
             "dispatched_at": o.dispatched_at, "delivered_at": o.delivered_at} for i, o, c in rows]


@router.get("/search")
def search(q: str, db: Session = Depends(get_db), _: User = Depends(require("trace:read"))):
    """Find batches by batch number, supplier batch number, or material code/name."""
    like = f"%{q}%"
    rows = db.scalars(select(MaterialBatch).join(Material).where(or_(
        MaterialBatch.batch_number.ilike(like), MaterialBatch.supplier_batch_no.ilike(like),
        Material.code.ilike(like), Material.name.ilike(like))).order_by(MaterialBatch.id.desc()).limit(50)).all()
    return [ref(b) for b in rows]


@router.get("/batch/{batch_id}")
def trace_batch(batch_id: int, db: Session = Depends(get_db), _: User = Depends(require("trace:read"))):
    b = db.get(MaterialBatch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    finished = b.material.is_finished_product
    # A batch may be one part of a lot that was split (partial transfer) or returned from rework: the lot's origin
    # (receipt / production) belongs to the root batch, and a recall must cover every batch in the family.
    root = batch_root(db, b)
    family = batch_family(db, root.id)

    # ---- backward: where did it come from? ----
    production, mo = None, None
    if finished:
        mo = db.scalar(select(ManufacturingOrder).where(ManufacturingOrder.output_batch_id == root.id))
        if mo:
            ip = db.scalars(select(Inspection).where(Inspection.mo_id == mo.id)).all()
            production = {
                "mo_id": mo.id, "mo_number": mo.mo_number, "status": mo.status, "formulation_id": mo.formulation_id,
                "planned_qty": mo.planned_qty, "quantity_produced": mo.quantity_produced,
                "quantity_rejected": mo.quantity_rejected, "quantity_reworked": mo.quantity_reworked,
                "rework_returned_qty": mo.rework_returned_qty,
                "started_at": mo.started_at, "completed_at": mo.completed_at, "authorized_by": mo.authorized_by,
                "stages": [{"name": s.name, "status": s.status, "started_at": s.started_at, "completed_at": s.completed_at,
                            "recorded_by": s.recorded_by, "notes": s.notes} for s in mo.stages],
                "in_process_inspections": [{"number": i.inspection_number, "status": i.status, "decided_by": i.decided_by,
                                            "decided_at": i.decided_at} for i in ip],
                "inputs": [{"batch": ref(a.batch), "consumed_qty": a.consumed_qty, "receipt": receipt_info(db, a.batch)}
                           for a in mo.allocations if (a.consumed_qty or 0) > 0],
            }

    # ---- forward: where did it go? ----
    used_in, affected = [], []
    if finished:
        affected = list(db.scalars(select(MaterialBatch).where(MaterialBatch.id.in_(family))))
    else:
        allocs = db.scalars(select(MaterialAllocation).where(MaterialAllocation.batch_id.in_(family),
                                                             MaterialAllocation.consumed_qty > 0)).all()
        for a in allocs:
            m = db.get(ManufacturingOrder, a.mo_id)
            out = db.get(MaterialBatch, m.output_batch_id) if m.output_batch_id else None
            used_in.append({"mo_number": m.mo_number, "mo_id": m.id, "consumed_qty": a.consumed_qty,
                            "from_batch": a.batch.batch_number,
                            "finished_batch": ref(out) if out else None})
            if out:
                for x in db.scalars(select(MaterialBatch).where(MaterialBatch.id.in_(batch_family(db, batch_root(db, out).id)))):
                    if x not in affected:
                        affected.append(x)
    dispatches = dispatches_of(db, [x.id for x in affected]) if affected else []

    customers: dict[int, dict] = {}
    for d in dispatches:
        c = customers.setdefault(d["customer_id"], {"customer": d["customer"], "customer_code": d["customer_code"],
                                                    "quantity": 0, "dispatches": []})
        c["quantity"] += d["quantity"]
        if d["dispatch_number"] not in c["dispatches"]:
            c["dispatches"].append(d["dispatch_number"])
    recall = {
        "affected_finished_batches": [ref(x) for x in affected],
        "customers": list(customers.values()),
        "total_dispatched": sum(d["quantity"] for d in dispatches),
        "total_in_stock": sum(x.quantity for x in affected),
    }

    # ---- history of this batch ----
    inspections = db.scalars(select(Inspection).where(Inspection.batch_id == b.id).order_by(Inspection.id)).all()
    devs = db.scalars(select(Deviation).where(Deviation.batch_id == b.id)).all()
    ledger = db.scalars(select(InventoryTransaction).where(InventoryTransaction.batch_id == b.id)
                        .order_by(InventoryTransaction.id)).all()
    transfers = db.scalars(select(StockTransfer).where(or_(StockTransfer.batch_id == b.id, StockTransfer.new_batch_id == b.id))
                           .order_by(StockTransfer.id)).all()
    parent = db.get(MaterialBatch, b.parent_batch_id) if b.parent_batch_id else None
    children = list(db.scalars(select(MaterialBatch).where(MaterialBatch.parent_batch_id == b.id).order_by(MaterialBatch.id)))
    audit_rows = db.scalars(select(AuditLog).where(AuditLog.entity == "material_batch", AuditLog.entity_id == str(b.id))
                            .order_by(AuditLog.id)).all()

    user_ids = {t.user_id for t in ledger if t.user_id} | {t.user_id for t in transfers} | {a.user_id for a in audit_rows if a.user_id}
    user_ids |= {i.inspector_id for i in inspections} | {i.decided_by for i in inspections if i.decided_by}
    if production:
        user_ids |= {s["recorded_by"] for s in production["stages"] if s["recorded_by"]}
        if production["authorized_by"]:
            user_ids.add(production["authorized_by"])
    people = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(user_ids)))} if user_ids else {}

    released = next((i for i in reversed(inspections) if i.status == "approved"), None)
    return {
        "batch": ref(b),
        "lineage": {"root": ref(root) if root.id != b.id else None, "parent": ref(parent) if parent else None,
                    "children": [ref(x) for x in children], "family_size": len(family)},
        "kind": "finished" if finished else "raw",
        "receipt": receipt_info(db, b),
        "production": production,
        "used_in": used_in,
        "dispatches": dispatches,
        "recall": recall,
        "release": {"released_at": released.decided_at, "released_by": released.decided_by,
                    "inspection": released.inspection_number} if released else None,
        "inspections": [{"number": i.inspection_number, "stage": i.stage, "template": i.template.name, "status": i.status,
                         "inspector_id": i.inspector_id, "decided_by": i.decided_by, "decided_at": i.decided_at,
                         "remarks": i.remarks, "failed_parameters": [r.parameter.name for r in i.results if not r.passed]}
                        for i in inspections],
        "deviations": [{"number": d.number, "title": d.title, "severity": d.severity, "status": d.status} for d in devs],
        "ledger": [{"type": t.type, "quantity": t.quantity, "reference": t.reference, "reason": t.reason,
                    "user_id": t.user_id, "created_at": t.created_at} for t in ledger],
        "transfers": [{"from_warehouse_id": t.from_warehouse_id, "from_location_id": t.from_location_id,
                       "to_warehouse_id": t.to_warehouse_id, "to_location_id": t.to_location_id, "reason": t.reason, "quantity": t.quantity,
                       "new_batch_id": t.new_batch_id, "batch_id": t.batch_id,
                       "user_id": t.user_id, "created_at": t.created_at} for t in transfers],
        "activity": [{"action": a.action, "old": a.old_values, "new": a.new_values, "user_id": a.user_id,
                      "timestamp": a.timestamp} for a in audit_rows],
        "people": people,
        "generated_on": date.today(),
    }
