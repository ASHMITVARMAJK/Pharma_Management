from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import audit, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import (
    Customer, DispatchItem, DispatchOrder, Inspection, InventoryTransaction, Material, MaterialBatch, StockTransfer,
    StorageLocation, User, Warehouse,
)
from app.schemas import inventory as inv
from app.schemas import ops as s
from app.services import batch_root, fefo_allocate, find_batch_by_code, get_setting_int, reserved_by_batch

router = APIRouter(prefix="/api/distribution", tags=["distribution"])
YEAR = lambda: datetime.now().year
CUST_FIELDS = ["code", "name", "kind", "contact_person", "email", "phone", "address", "license_no", "is_active"]


# ---------- Customers / distributors ----------
@router.get("/customers", response_model=list[s.CustomerOut])
def list_customers(q: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("dispatch:read"))):
    stmt = select(Customer).order_by(Customer.name)
    if q:
        stmt = stmt.where(Customer.name.ilike(f"%{q}%") | Customer.code.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.post("/customers", response_model=s.CustomerOut)
def create_customer(body: s.CustomerIn, db: Session = Depends(get_db), u: User = Depends(require("dispatch:write"))):
    c = Customer(**body.model_dump())
    db.add(c)
    commit(db)
    audit(db, u, "create", "customer", c.id, new=body.model_dump())
    commit(db)
    return c


@router.put("/customers/{cid}", response_model=s.CustomerOut)
def update_customer(cid: int, body: s.CustomerIn, db: Session = Depends(get_db), u: User = Depends(require("dispatch:write"))):
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404, "Customer not found")
    old = {k: getattr(c, k) for k in CUST_FIELDS}
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    audit(db, u, "update", "customer", cid, old=old, new=body.model_dump())
    commit(db)
    return c


# ---------- Finished-product stock ----------
@router.get("/finished-stock")
def finished_stock(warehouse_id: int | None = None, db: Session = Depends(get_db), _: User = Depends(require("dispatch:read"))):
    """Finished-product batches with stock, in FEFO order, with reserved / free quantities."""
    reserved = reserved_by_batch(db)
    today = date.today()
    stmt = (select(MaterialBatch).join(Material).where(Material.is_finished_product.is_(True), MaterialBatch.quantity > 0)
            .order_by(MaterialBatch.expiry_date, MaterialBatch.id))
    if warehouse_id:
        stmt = stmt.where(MaterialBatch.warehouse_id == warehouse_id)
    rows = db.scalars(stmt).all()
    return [{"id": b.id, "batch_number": b.batch_number, "product": f"{b.material.code} – {b.material.name}",
             "material_id": b.material_id, "status": b.status, "quantity": b.quantity, "reserved": reserved.get(b.id, 0),
             "free": b.quantity - reserved.get(b.id, 0), "expiry_date": b.expiry_date,
             "days_to_expiry": (b.expiry_date - today).days if b.expiry_date else None,
             "warehouse_id": b.warehouse_id, "location_id": b.location_id} for b in rows]


# ---------- Dispatch orders ----------
def _d(db, did) -> DispatchOrder:
    d = db.get(DispatchOrder, did)
    if not d:
        raise HTTPException(404, "Dispatch order not found")
    return d


@router.get("/dispatches", response_model=list[s.DispatchOut])
def list_dispatches(status: str | None = None, customer_id: int | None = None, q: str | None = None,
                    warehouse_id: int | None = None, db: Session = Depends(get_db), _: User = Depends(require("dispatch:read"))):
    stmt = select(DispatchOrder).order_by(DispatchOrder.id.desc())
    if warehouse_id:  # orders that draw stock from this warehouse
        stmt = stmt.where(DispatchOrder.id.in_(select(DispatchItem.dispatch_id).join(
            MaterialBatch, MaterialBatch.id == DispatchItem.batch_id).where(MaterialBatch.warehouse_id == warehouse_id)))
    if status:
        stmt = stmt.where(DispatchOrder.status == status)
    if customer_id:
        stmt = stmt.where(DispatchOrder.customer_id == customer_id)
    if q:
        stmt = stmt.where(DispatchOrder.dispatch_number.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.post("/dispatches", response_model=s.DispatchOut)
def create_dispatch(body: s.DispatchIn, db: Session = Depends(get_db), u: User = Depends(require("dispatch:write"))):
    cust = db.get(Customer, body.customer_id)
    if not cust or not cust.is_active:
        raise HTTPException(400, "Unknown or inactive customer")
    wanted: dict[int, float] = {}
    for line in body.items:
        m = db.get(Material, line.material_id)
        if not m or not m.is_finished_product:
            raise HTTPException(400, f"Material id {line.material_id} is not a finished product")
        wanted[m.id] = wanted.get(m.id, 0) + line.quantity
    reserved = reserved_by_batch(db)
    items, shortages = [], []
    for mid, qty in wanted.items():
        got, short = fefo_allocate(db, mid, qty, reserved, body.min_days_to_expiry)
        if short > 1e-9:
            m = db.get(Material, mid)
            shortages.append(f"{m.code} short by {short:g} {m.unit}"
                             + (f" (stock with ≥{body.min_days_to_expiry} days shelf life)" if body.min_days_to_expiry else ""))
        for b, q in got:
            items.append(DispatchItem(batch_id=b.id, material_id=mid, quantity=q))
            reserved[b.id] = reserved.get(b.id, 0) + q
    if shortages:
        raise HTTPException(409, "Insufficient released stock: " + "; ".join(shortages))
    d = DispatchOrder(customer_id=cust.id, notes=body.notes, created_by=u.id, items=items)
    db.add(d)
    db.flush()
    d.dispatch_number = f"DSP-{YEAR()}-{d.id:05d}"
    audit(db, u, "create", "dispatch_order", d.id, new={"number": d.dispatch_number, "customer": cust.code,
          "allocations": [{"batch_id": i.batch_id, "qty": i.quantity} for i in items]})
    commit(db)
    return d


@router.post("/dispatches/{did}/dispatch", response_model=s.DispatchOut)
def ship(did: int, db: Session = Depends(get_db), u: User = Depends(require("dispatch:ship"))):
    d = _d(db, did)
    if d.status != "allocated":
        raise HTTPException(409, f"Cannot dispatch an order in status '{d.status}'")
    if get_setting_int(db, "require_scan_on_dispatch"):
        todo = [i.batch.batch_number for i in d.items if not i.verified_at]
        if todo:
            raise HTTPException(409, "Scan every picked batch before shipping (policy is on). Not yet scanned: " + ", ".join(todo))
    for i in d.items:
        b = i.batch
        if b.status != "released":
            raise HTTPException(409, f"Batch {b.batch_number} is no longer released ({b.status})")
        if b.expiry_date and b.expiry_date <= date.today():
            raise HTTPException(409, f"Batch {b.batch_number} has expired")
        if b.quantity + 1e-9 < i.quantity:
            raise HTTPException(409, f"Batch {b.batch_number} no longer has {i.quantity:g} in stock")
    for i in d.items:
        i.batch.quantity -= i.quantity
        db.add(InventoryTransaction(batch_id=i.batch_id, material_id=i.material_id, type="issue", quantity=-i.quantity,
                                    reference=d.dispatch_number, reason=f"Dispatched to {d.customer.name}", user_id=u.id))
    d.status, d.dispatched_at, d.dispatched_by = "dispatched", datetime.now(timezone.utc), u.id
    audit(db, u, "update", "dispatch_order", d.id, old={"status": "allocated"}, new={"status": "dispatched"})
    commit(db)
    return d


@router.post("/dispatches/{did}/verify-scan", response_model=s.DispatchOut)
def verify_scan(did: int, body: s.ScanIn, db: Session = Depends(get_db), u: User = Depends(require("dispatch:ship"))):
    """Pick verification: scan the label of a batch that was physically picked. Only batches allocated to this order are
    accepted, so picking the wrong batch (e.g. a later-expiry lot) is caught before shipping."""
    d = _d(db, did)
    if d.status != "allocated":
        raise HTTPException(409, f"Only allocated (not yet shipped) orders can be verified (current: {d.status})")
    code = body.code.strip()
    b = find_batch_by_code(db, code)
    item = next((i for i in d.items if b and i.batch_id == b.id), None)
    if not item:
        audit(db, u, "scan_mismatch", "dispatch_order", d.id, new={"scanned": code[:80], "found_batch": b.batch_number if b else None})
        commit(db)
        allowed = ", ".join(i.batch.batch_number for i in d.items)
        raise HTTPException(409, f"'{code}' is not allocated to {d.dispatch_number}. Pick: {allowed}")
    if not item.verified_at:
        item.verified_at, item.verified_by = datetime.now(timezone.utc), u.id
        audit(db, u, "scan_verify", "dispatch_order", d.id, new={"batch": item.batch.batch_number, "qty": item.quantity})
        commit(db)
    return d


@router.post("/dispatches/{did}/deliver", response_model=s.DispatchOut)
def deliver(did: int, db: Session = Depends(get_db), u: User = Depends(require("dispatch:ship"))):
    d = _d(db, did)
    if d.status != "dispatched":
        raise HTTPException(409, f"Only dispatched orders can be marked delivered (current: {d.status})")
    d.status, d.delivered_at = "delivered", datetime.now(timezone.utc)
    audit(db, u, "update", "dispatch_order", d.id, old={"status": "dispatched"}, new={"status": "delivered"})
    commit(db)
    return d


@router.post("/dispatches/{did}/cancel", response_model=s.DispatchOut)
def cancel(did: int, db: Session = Depends(get_db), u: User = Depends(require("dispatch:write"))):
    d = _d(db, did)
    if d.status != "allocated":
        raise HTTPException(409, "Only allocated (not yet shipped) orders can be cancelled")
    d.status = "cancelled"  # reservation is released automatically
    audit(db, u, "update", "dispatch_order", d.id, old={"status": "allocated"}, new={"status": "cancelled"})
    commit(db)
    return d


# ---------- Warehouse transfers ----------
@router.get("/transfers", response_model=list[s.TransferOut])
def list_transfers(batch_id: int | None = None, warehouse_id: int | None = None, db: Session = Depends(get_db),
                   _: User = Depends(require("inventory:read"))):
    stmt = select(StockTransfer).order_by(StockTransfer.id.desc()).limit(300)
    if batch_id:
        stmt = stmt.where(StockTransfer.batch_id == batch_id)
    if warehouse_id:
        stmt = stmt.where(or_(StockTransfer.from_warehouse_id == warehouse_id, StockTransfer.to_warehouse_id == warehouse_id))
    return db.scalars(stmt).all()


@router.post("/transfers", response_model=s.TransferOut)
def transfer(body: s.TransferIn, db: Session = Depends(get_db), u: User = Depends(require("inventory:write"))):
    """Move a batch, or just part of it. A partial move splits the batch: the moved quantity becomes a new batch
    (same material, supplier, dates and QC status; number <original>-S1, -S2...) that stays linked to the original for
    traceability. Whole-batch moves keep the same batch."""
    b = db.get(MaterialBatch, body.batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    if b.quantity <= 0:
        raise HTTPException(400, "Batch has no stock to transfer")
    wh = db.get(Warehouse, body.to_warehouse_id)
    if not wh:
        raise HTTPException(400, "Unknown destination warehouse")
    if body.to_location_id:
        loc = db.get(StorageLocation, body.to_location_id)
        if not loc or loc.warehouse_id != wh.id:
            raise HTTPException(400, "Destination location does not belong to the destination warehouse")
    if b.warehouse_id == wh.id and b.location_id == body.to_location_id:
        raise HTTPException(400, "Batch is already there")
    qty = body.quantity
    if qty is not None and qty > b.quantity + 1e-9:
        raise HTTPException(400, f"Only {b.quantity:g} is available in this batch")
    whole = qty is None or qty >= b.quantity - 1e-9
    held = reserved_by_batch(db).get(b.id, 0)
    if whole:
        if held > 1e-9:
            raise HTTPException(409, "Batch has reserved stock (production or dispatch); cancel those reservations "
                                     "or transfer only the free quantity")
    elif qty > b.quantity - held + 1e-9:
        raise HTTPException(409, f"Only {b.quantity - held:g} of this batch is free ({held:g} is reserved)")

    old = {"warehouse_id": b.warehouse_id, "location_id": b.location_id}
    where = f"wh{old['warehouse_id']}/loc{old['location_id']} -> wh{wh.id}/loc{body.to_location_id}"
    note = f": {body.reason}" if body.reason else ""
    if whole:
        t = StockTransfer(batch_id=b.id, from_warehouse_id=b.warehouse_id, from_location_id=b.location_id,
                          to_warehouse_id=wh.id, to_location_id=body.to_location_id, quantity=b.quantity,
                          reason=body.reason, user_id=u.id)
        db.add(t)
        b.warehouse_id, b.location_id = wh.id, body.to_location_id
        db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="transfer", quantity=0, user_id=u.id,
                                    reason=f"Transfer {where}{note}"))
        audit(db, u, "update", "material_batch", b.id, old=old, new={"warehouse_id": wh.id, "location_id": body.to_location_id})
        commit(db)
        return t

    # ---- partial: split off a child batch ----
    if db.scalar(select(Inspection.id).where(Inspection.batch_id == b.id, Inspection.status.in_(("pending", "tested")))):
        raise HTTPException(409, "This batch has an open QC inspection; finish it before splitting the batch")
    root = batch_root(db, b)
    n = (db.scalar(select(func.count()).select_from(MaterialBatch).where(MaterialBatch.batch_number.like(f"{root.batch_number}-S%"))) or 0) + 1
    child = MaterialBatch(batch_number=f"{root.batch_number}-S{n}", material_id=b.material_id, supplier_id=b.supplier_id,
                          supplier_batch_no=b.supplier_batch_no, grn_id=b.grn_id, warehouse_id=wh.id, location_id=body.to_location_id,
                          mfg_date=b.mfg_date, expiry_date=b.expiry_date, quantity=qty, status=b.status, parent_batch_id=b.id)
    db.add(child)
    db.flush()
    b.quantity = b.quantity - qty
    t = StockTransfer(batch_id=b.id, from_warehouse_id=old["warehouse_id"], from_location_id=old["location_id"],
                      to_warehouse_id=wh.id, to_location_id=body.to_location_id, quantity=qty, new_batch_id=child.id,
                      reason=body.reason, user_id=u.id)
    db.add(t)
    db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="transfer", quantity=-qty, user_id=u.id,
                                reason=f"Split {qty:g} off to {child.batch_number} ({where}){note}"))
    db.add(InventoryTransaction(batch_id=child.id, material_id=b.material_id, type="transfer", quantity=qty, user_id=u.id,
                                reason=f"Split from {b.batch_number} ({where}){note}"))
    audit(db, u, "create", "material_batch", child.id, new={"batch_number": child.batch_number, "split_from": b.batch_number,
                                                            "qty": qty, "warehouse_id": wh.id, "status": child.status})
    audit(db, u, "update", "material_batch", b.id, old={"quantity": b.quantity + qty}, new={"quantity": b.quantity, "split_to": child.batch_number})
    commit(db)
    return t
