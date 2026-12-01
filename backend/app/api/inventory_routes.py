from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import approvals
from app.esign import SignIn
from app.api.deps import audit, current_user, require
from app.services import get_setting_int, reserved_by_batch
from app.api.routes import commit
from app.db.session import get_db
from app.models import (
    GoodsReceipt, InventoryTransaction, Material, MaterialBatch, PurchaseOrder, PurchaseOrderItem,
    StorageLocation, Supplier, User, Warehouse,
)
from app.schemas import inventory as s

router = APIRouter(prefix="/api")


# ---------- Warehouses ----------
@router.get("/warehouses", response_model=list[s.WarehouseOut], tags=["warehouses"])
def list_warehouses(db: Session = Depends(get_db), _: User = Depends(require("inventory:read"))):
    return db.scalars(select(Warehouse).order_by(Warehouse.code)).all()


@router.post("/warehouses", response_model=s.WarehouseOut, tags=["warehouses"])
def create_warehouse(body: s.WarehouseIn, db: Session = Depends(get_db), u: User = Depends(require("warehouse:write"))):
    w = Warehouse(**body.model_dump())
    db.add(w)
    commit(db)
    audit(db, u, "create", "warehouse", w.id, new=body.model_dump())
    commit(db)
    return w


@router.post("/warehouses/{wid}/locations", response_model=s.LocationOut, tags=["warehouses"])
def create_location(wid: int, body: s.LocationIn, db: Session = Depends(get_db), u: User = Depends(require("warehouse:write"))):
    if not db.get(Warehouse, wid):
        raise HTTPException(404, "Warehouse not found")
    loc = StorageLocation(warehouse_id=wid, **body.model_dump())
    db.add(loc)
    commit(db)
    audit(db, u, "create", "storage_location", loc.id, new={"warehouse_id": wid, **body.model_dump()})
    commit(db)
    return loc


# ---------- Purchase orders ----------
def _get_po(db, po_id) -> PurchaseOrder:
    po = db.get(PurchaseOrder, po_id)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    return po


@router.get("/purchase-orders", response_model=list[s.POOut], tags=["procurement"])
def list_pos(status: str | None = None, q: str | None = None, db: Session = Depends(get_db),
             _: User = Depends(require("po:read"))):
    stmt = select(PurchaseOrder).order_by(PurchaseOrder.id.desc())
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    if q:
        stmt = stmt.where(PurchaseOrder.po_number.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.get("/purchase-orders/{po_id}", response_model=s.POOut, tags=["procurement"])
def get_po(po_id: int, db: Session = Depends(get_db), _: User = Depends(require("po:read"))):
    return _get_po(db, po_id)


@router.post("/purchase-orders", response_model=s.POOut, tags=["procurement"])
def create_po(body: s.POIn, db: Session = Depends(get_db), u: User = Depends(require("po:write"))):
    sup = db.get(Supplier, body.supplier_id)
    if not sup or not sup.is_active:
        raise HTTPException(400, "Unknown or inactive supplier")
    for it in body.items:
        m = db.get(Material, it.material_id)
        if not m or not m.is_active:
            raise HTTPException(400, f"Unknown or inactive material id {it.material_id}")
    po = PurchaseOrder(supplier_id=body.supplier_id, notes=body.notes, expected_date=body.expected_date, created_by=u.id,
                       items=[PurchaseOrderItem(**i.model_dump()) for i in body.items])
    db.add(po)
    db.flush()
    po.po_number = f"PO-{datetime.now().year}-{po.id:05d}"
    audit(db, u, "create", "purchase_order", po.id, new={"po_number": po.po_number, "supplier_id": po.supplier_id,
                                                        "items": len(body.items)})
    commit(db)
    return po


def _transition(db, po, user, allowed_from, to, action):
    if po.status not in allowed_from:
        raise HTTPException(409, f"Cannot {action} a purchase order in status '{po.status}'")
    old = po.status
    po.status = to
    audit(db, user, action, "purchase_order", po.id, old={"status": old}, new={"status": to})


@router.post("/purchase-orders/{po_id}/submit", response_model=s.POOut, tags=["procurement"])
def submit_po(po_id: int, db: Session = Depends(get_db), u: User = Depends(require("po:write"))):
    po = _get_po(db, po_id)
    _transition(db, po, u, {"draft"}, "pending_approval", "submit")
    commit(db)
    return po


def _decide(db, po_id, user, to, action, body=None):
    """One approver's decision. With a multi-step workflow the order stays 'pending_approval' until every step is approved."""
    po = _get_po(db, po_id)
    if po.status != "pending_approval":
        raise HTTPException(409, f"Cannot {action} a purchase order in status '{po.status}'")
    out = approvals.decide(db, user, "purchase_order", po.id, action=action, password=body.password if body else None,
                           comment=body.comment if body else None)
    if out.rejected or out.completed:
        _transition(db, po, user, {"pending_approval"}, to, action)
        po.approved_by, po.approved_at = user.id, datetime.now(timezone.utc)
    commit(db)
    return po


@router.post("/purchase-orders/{po_id}/approve", response_model=s.POOut, tags=["procurement"])
def approve_po(po_id: int, body: SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _decide(db, po_id, u, "approved", "approve", body)


@router.post("/purchase-orders/{po_id}/reject", response_model=s.POOut, tags=["procurement"])
def reject_po(po_id: int, body: SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _decide(db, po_id, u, "rejected", "reject", body)


@router.post("/purchase-orders/{po_id}/cancel", response_model=s.POOut, tags=["procurement"])
def cancel_po(po_id: int, db: Session = Depends(get_db), u: User = Depends(require("po:write"))):
    po = _get_po(db, po_id)
    _transition(db, po, u, {"draft", "pending_approval", "approved"}, "cancelled", "cancel")
    approvals.cancel_open(db, "purchase_order", po.id)
    commit(db)
    return po


# ---------- Goods receipt ----------
@router.post("/goods-receipts", response_model=s.ReceiptOut, tags=["procurement"])
def receive_goods(body: s.ReceiptIn, db: Session = Depends(get_db), u: User = Depends(require("inventory:write"))):
    po = _get_po(db, body.po_id)
    if po.status not in ("approved", "partially_received"):
        raise HTTPException(409, f"Cannot receive against a purchase order in status '{po.status}'")
    wh = db.get(Warehouse, body.warehouse_id)
    if not wh:
        raise HTTPException(400, "Unknown warehouse")
    items = {i.id: i for i in po.items}
    incoming: dict[int, float] = {}
    for r in body.items:
        it = items.get(r.po_item_id)
        if not it:
            raise HTTPException(400, f"Item {r.po_item_id} does not belong to this purchase order")
        incoming[it.id] = incoming.get(it.id, 0) + r.quantity
        if incoming[it.id] > it.quantity - it.received_qty + 1e-9:
            raise HTTPException(400, f"Over-receipt for {it.material.code}: only {it.quantity - it.received_qty:g} outstanding")
        if r.expiry_date <= date.today():
            raise HTTPException(400, f"Expiry date for {it.material.code} must be in the future")
        if r.mfg_date and r.mfg_date > r.expiry_date:
            raise HTTPException(400, "Manufacturing date is after expiry date")
        if r.location_id:
            loc = db.get(StorageLocation, r.location_id)
            if not loc or loc.warehouse_id != wh.id:
                raise HTTPException(400, "Storage location does not belong to the chosen warehouse")

    grn = GoodsReceipt(po_id=po.id, warehouse_id=wh.id, invoice_no=body.invoice_no, received_by=u.id)
    db.add(grn)
    db.flush()
    grn.grn_number = f"GRN-{datetime.now().year}-{grn.id:05d}"
    for r in body.items:
        it = items[r.po_item_id]
        batch = MaterialBatch(material_id=it.material_id, supplier_id=po.supplier_id, supplier_batch_no=r.supplier_batch_no,
                              grn_id=grn.id, warehouse_id=wh.id, location_id=r.location_id, mfg_date=r.mfg_date,
                              expiry_date=r.expiry_date, quantity=r.quantity, status="quarantine")
        db.add(batch)
        db.flush()
        batch.batch_number = f"B{datetime.now().year}-{batch.id:06d}"
        it.received_qty = it.received_qty + r.quantity
        db.add(InventoryTransaction(batch_id=batch.id, material_id=it.material_id, type="receipt", quantity=r.quantity,
                                    reference=grn.grn_number, reason="Goods receipt (quarantined pending QC)", user_id=u.id))
        audit(db, u, "create", "material_batch", batch.id, new={"batch_number": batch.batch_number, "qty": r.quantity,
                                                               "grn": grn.grn_number, "status": "quarantine"})
    po.status = "received" if all(i.received_qty >= i.quantity - 1e-9 for i in po.items) else "partially_received"
    audit(db, u, "create", "goods_receipt", grn.id, new={"grn_number": grn.grn_number, "po": po.po_number, "po_status": po.status})
    commit(db)
    return grn


# ---------- Stock ----------
@router.get("/stock/batches", response_model=list[s.BatchOut], tags=["inventory"])
def list_batches(material_id: int | None = None, status: str | None = None, warehouse_id: int | None = None,
                 q: str | None = None, in_stock_only: bool = True, db: Session = Depends(get_db),
                 _: User = Depends(require("inventory:read"))):
    stmt = select(MaterialBatch).order_by(MaterialBatch.expiry_date, MaterialBatch.id)  # FEFO order
    if material_id:
        stmt = stmt.where(MaterialBatch.material_id == material_id)
    if status:
        stmt = stmt.where(MaterialBatch.status == status)
    if warehouse_id:
        stmt = stmt.where(MaterialBatch.warehouse_id == warehouse_id)
    if q:
        stmt = stmt.where(MaterialBatch.batch_number.ilike(f"%{q}%") | MaterialBatch.supplier_batch_no.ilike(f"%{q}%"))
    if in_stock_only:
        stmt = stmt.where(MaterialBatch.quantity > 0)
    return db.scalars(stmt).all()


@router.get("/stock/summary", tags=["inventory"])
def stock_summary(warehouse_id: int | None = None, db: Session = Depends(get_db), _: User = Depends(require("inventory:read"))):
    today = date.today()
    reserved = reserved_by_batch(db)
    rows = []
    for m in db.scalars(select(Material).where(Material.is_active.is_(True)).order_by(Material.code)):
        stmt = select(MaterialBatch).where(MaterialBatch.material_id == m.id, MaterialBatch.quantity > 0)
        if warehouse_id:
            stmt = stmt.where(MaterialBatch.warehouse_id == warehouse_id)
        bs = db.scalars(stmt).all()
        available = sum(b.quantity - reserved.get(b.id, 0) for b in bs
                        if b.status == "released" and b.expiry_date and b.expiry_date > today)
        rows.append({
            "material_id": m.id, "code": m.code, "name": m.name, "unit": m.unit, "reorder_level": float(m.reorder_level),
            "available": available,
            "reserved": sum(reserved.get(b.id, 0) for b in bs),
            "quarantine": sum(b.quantity for b in bs if b.status == "quarantine"),
            "rejected": sum(b.quantity for b in bs if b.status == "rejected"),
            "recalled": sum(b.quantity for b in bs if b.status == "recalled"),
            "expired": sum(b.quantity for b in bs if b.expiry_date and b.expiry_date <= today and b.status != "rejected"),
            "low_stock": float(m.reorder_level) > 0 and available < float(m.reorder_level),
        })
    return rows


@router.get("/stock/alerts", tags=["inventory"])
def stock_alerts(days: int | None = None, db: Session = Depends(get_db), _: User = Depends(require("inventory:read"))):
    days = days or get_setting_int(db, "near_expiry_days")
    today, horizon = date.today(), date.today() + timedelta(days=days)
    live = select(MaterialBatch).where(MaterialBatch.quantity > 0, MaterialBatch.status != "rejected")
    brief = lambda b: {"batch_id": b.id, "batch_number": b.batch_number, "material": b.material.name,
                       "quantity": b.quantity, "expiry_date": b.expiry_date, "status": b.status}
    expired = db.scalars(live.where(MaterialBatch.expiry_date <= today)).all()
    near = db.scalars(live.where(MaterialBatch.expiry_date > today, MaterialBatch.expiry_date <= horizon)
                      .order_by(MaterialBatch.expiry_date)).all()
    return {"low_stock": [r for r in stock_summary(db=db, _=_) if r["low_stock"]],
            "near_expiry": [brief(b) for b in near], "expired": [brief(b) for b in expired], "window_days": days}


@router.post("/stock/batches/{bid}/adjust", response_model=s.BatchOut, tags=["inventory"])
def adjust_stock(bid: int, body: s.AdjustIn, db: Session = Depends(get_db), u: User = Depends(require("inventory:adjust"))):
    b = db.get(MaterialBatch, bid)
    if not b:
        raise HTTPException(404, "Batch not found")
    held = reserved_by_batch(db).get(b.id, 0)
    if body.quantity_change == 0 or b.quantity + body.quantity_change < 0:
        raise HTTPException(400, "Adjustment must be non-zero and cannot make stock negative")
    if b.quantity + body.quantity_change < held - 1e-9:
        raise HTTPException(409, f"{held:g} of this batch is reserved by manufacturing orders; cannot adjust below that")
    old = b.quantity
    b.quantity = old + body.quantity_change
    db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="adjustment",
                                quantity=body.quantity_change, reason=body.reason, user_id=u.id))
    audit(db, u, "update", "material_batch", b.id, old={"quantity": old}, new={"quantity": b.quantity, "reason": body.reason})
    commit(db)
    return b


@router.post("/stock/batches/{bid}/status", response_model=s.BatchOut, tags=["inventory"])
def set_batch_status(bid: int, body: s.StatusIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Superuser-only override. Normal release/rejection goes through QC inspections (/api/quality)."""
    if not u.is_superuser:
        raise HTTPException(403, "Batches are released or rejected through a quality inspection")
    b = db.get(MaterialBatch, bid)
    if not b:
        raise HTTPException(404, "Batch not found")
    if b.status != "quarantine":
        raise HTTPException(409, f"Only quarantined batches can be changed (current: {b.status})")
    if body.status == "quarantine":
        raise HTTPException(400, "Batch is already in quarantine")
    if body.status == "released" and b.expiry_date and b.expiry_date <= date.today():
        raise HTTPException(400, "Cannot release an expired batch")
    old = b.status
    b.status = body.status
    db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="status_change", quantity=0,
                                reason=f"{old} -> {body.status}" + (f": {body.reason}" if body.reason else ""), user_id=u.id))
    audit(db, u, "update", "material_batch", b.id, old={"status": old}, new={"status": b.status, "reason": body.reason})
    commit(db)
    return b


@router.get("/stock/transactions", response_model=list[s.TxOut], tags=["inventory"])
def list_transactions(batch_id: int | None = None, material_id: int | None = None, limit: int = 200,
                      db: Session = Depends(get_db), _: User = Depends(require("inventory:read"))):
    stmt = select(InventoryTransaction).order_by(InventoryTransaction.id.desc()).limit(min(limit, 1000))
    if batch_id:
        stmt = stmt.where(InventoryTransaction.batch_id == batch_id)
    if material_id:
        stmt = stmt.where(InventoryTransaction.material_id == material_id)
    return db.scalars(stmt).all()
