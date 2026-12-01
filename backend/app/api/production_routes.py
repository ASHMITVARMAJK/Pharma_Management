import calendar
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import approvals
from app.esign import SignIn
from app.api.deps import audit, current_user, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import (
    Formulation, FormulationItem, InventoryTransaction, ManufacturingOrder, Material, MaterialAllocation,
    MaterialBatch, ProductionStage, StorageLocation, User, Warehouse,
)
from app.schemas import qp as s
from app.services import fefo_allocate, fefo_candidates, reserved_by_batch

router = APIRouter(prefix="/api/production", tags=["production"])
STAGES = ["Dispensing", "Blending / Granulation", "Compression / Filling", "Coating", "Packaging"]
YEAR = lambda: datetime.now().year


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ---------- Formulations (BOM) ----------
@router.get("/formulations", response_model=list[s.FormulationOut])
def list_formulations(product_id: int | None = None, status: str | None = None, db: Session = Depends(get_db),
                      _: User = Depends(require("production:read"))):
    stmt = select(Formulation).order_by(Formulation.product_id, Formulation.version.desc())
    if product_id:
        stmt = stmt.where(Formulation.product_id == product_id)
    if status:
        stmt = stmt.where(Formulation.status == status)
    return db.scalars(stmt).all()


@router.post("/formulations", response_model=s.FormulationOut)
def create_formulation(body: s.FormulationIn, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    p = db.get(Material, body.product_id)
    if not p or not p.is_finished_product:
        raise HTTPException(400, "Product must be an existing finished product")
    seen = set()
    for it in body.items:
        m = db.get(Material, it.material_id)
        if not m or m.is_finished_product:
            raise HTTPException(400, f"Material id {it.material_id} must be an existing raw material / packaging item")
        if it.material_id in seen:
            raise HTTPException(400, f"Duplicate material {m.code} in formulation")
        seen.add(it.material_id)
    version = (db.scalar(select(func.max(Formulation.version)).where(Formulation.product_id == p.id)) or 0) + 1
    f = Formulation(product_id=p.id, version=version, batch_size=body.batch_size, created_by=u.id,
                    items=[FormulationItem(**i.model_dump()) for i in body.items])
    db.add(f)
    commit(db)
    audit(db, u, "create", "formulation", f.id, new={"product": p.code, "version": version, "items": len(body.items)})
    commit(db)
    return f


@router.post("/formulations/{fid}/approve", response_model=s.FormulationOut)
def approve_formulation(fid: int, body: SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    f = db.get(Formulation, fid)
    if not f:
        raise HTTPException(404, "Formulation not found")
    if f.status != "draft":
        raise HTTPException(409, f"Formulation is {f.status}")
    out = approvals.decide(db, u, "formulation", f.id, password=body.password if body else None, comment=body.comment if body else None)
    if not out.completed:  # more approval steps to go; it stays a draft
        commit(db)
        return f
    for old in db.scalars(select(Formulation).where(Formulation.product_id == f.product_id, Formulation.status == "approved")):
        old.status = "obsolete"
        audit(db, u, "update", "formulation", old.id, old={"status": "approved"}, new={"status": "obsolete"})
    f.status, f.approved_by = "approved", u.id
    audit(db, u, "approve", "formulation", f.id, old={"status": "draft"}, new={"status": "approved"})
    commit(db)
    return f


# ---------- Manufacturing orders ----------
def _mo(db, mid) -> ManufacturingOrder:
    mo = db.get(ManufacturingOrder, mid)
    if not mo:
        raise HTTPException(404, "Manufacturing order not found")
    return mo


@router.get("/orders", response_model=list[s.MOOut])
def list_orders(status: str | None = None, q: str | None = None, db: Session = Depends(get_db),
                _: User = Depends(require("production:read"))):
    stmt = select(ManufacturingOrder).order_by(ManufacturingOrder.id.desc())
    if status:
        stmt = stmt.where(ManufacturingOrder.status == status)
    if q:
        stmt = stmt.where(ManufacturingOrder.mo_number.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.get("/orders/{mid}", response_model=s.MOOut)
def get_order(mid: int, db: Session = Depends(get_db), _: User = Depends(require("production:read"))):
    return _mo(db, mid)


def new_order(db, u, formulation_id: int, planned_qty: float, planned_start, notes) -> ManufacturingOrder:
    """Create a planned manufacturing order (no commit - the caller commits). Shared with production plans."""
    f = db.get(Formulation, formulation_id)
    if not f or f.status != "approved":
        raise HTTPException(400, "A manufacturing order needs an approved formulation")
    mo = ManufacturingOrder(formulation_id=f.id, product_id=f.product_id, planned_qty=planned_qty,
                            planned_start=planned_start, notes=notes, created_by=u.id,
                            stages=[ProductionStage(sequence=n + 1, name=name) for n, name in enumerate(STAGES)])
    db.add(mo)
    db.flush()
    mo.mo_number = f"MO-{YEAR()}-{mo.id:05d}"
    audit(db, u, "create", "manufacturing_order", mo.id, new={"mo_number": mo.mo_number, "product": f.product.code, "qty": planned_qty})
    return mo


@router.post("/orders", response_model=s.MOOut)
def create_order(body: s.MOIn, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    mo = new_order(db, u, body.formulation_id, body.planned_qty, body.planned_start, body.notes)
    commit(db)
    return mo


def _availability(db, mo, reserved):
    rows = []
    for r in mo.requirements:
        free = sum(fr for _, fr in fefo_candidates(db, r["material_id"], reserved))
        rows.append({**r, "available": free, "short": max(r["required"] - free, 0)})
    return rows


@router.get("/orders/{mid}/availability")
def availability(mid: int, db: Session = Depends(get_db), _: User = Depends(require("production:read"))):
    mo = _mo(db, mid)
    reserved = reserved_by_batch(db, exclude_mo_id=mo.id)
    rows = _availability(db, mo, reserved)
    return {"ok": all(r["short"] <= 1e-9 for r in rows), "materials": rows}


@router.post("/orders/{mid}/authorize", response_model=s.MOOut)
def authorize(mid: int, body: SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    mo = _mo(db, mid)
    if mo.status != "planned":
        raise HTTPException(409, f"Cannot authorize an order in status '{mo.status}'")
    out = approvals.decide(db, u, "manufacturing_order", mo.id, password=body.password if body else None, comment=body.comment if body else None)
    if not out.completed:  # more approval steps to go: nothing is reserved until the LAST step approves
        commit(db)
        return mo
    reserved = reserved_by_batch(db)
    allocs, shortages = [], []
    for r in mo.requirements:
        got, short = fefo_allocate(db, r["material_id"], r["required"], reserved)
        if short > 1e-9:
            shortages.append(f"{r['code']} short by {short:g} {r['unit']}")
        for b, q in got:
            allocs.append(MaterialAllocation(batch_id=b.id, quantity=q))
            reserved[b.id] = reserved.get(b.id, 0) + q
    if shortages:
        raise HTTPException(409, "Insufficient released stock: " + "; ".join(shortages))
    mo.allocations = allocs
    mo.status, mo.authorized_by = "authorized", u.id
    audit(db, u, "approve", "manufacturing_order", mo.id, old={"status": "planned"},
          new={"status": "authorized", "allocated_batches": len(allocs)})
    commit(db)
    return mo


@router.post("/orders/{mid}/start", response_model=s.MOOut)
def start_order(mid: int, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    mo = _mo(db, mid)
    if mo.status != "authorized":
        raise HTTPException(409, "Only authorized orders can be started")
    mo.status, mo.started_at = "in_progress", datetime.now(timezone.utc)
    audit(db, u, "update", "manufacturing_order", mo.id, old={"status": "authorized"}, new={"status": "in_progress"})
    commit(db)
    return mo


@router.post("/orders/{mid}/cancel", response_model=s.MOOut)
def cancel_order(mid: int, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    mo = _mo(db, mid)
    if mo.status not in ("planned", "authorized"):
        raise HTTPException(409, f"Cannot cancel an order in status '{mo.status}'")
    old = mo.status
    mo.status = "cancelled"  # reservations are released automatically (only authorized / in_progress reserve)
    approvals.cancel_open(db, "manufacturing_order", mo.id)
    audit(db, u, "update", "manufacturing_order", mo.id, old={"status": old}, new={"status": "cancelled"})
    commit(db)
    return mo


@router.post("/orders/{mid}/stages/{seq}/{action}", response_model=s.MOOut)
def stage_action(mid: int, seq: int, action: str, body: s.StageAction | None = None, db: Session = Depends(get_db),
                 u: User = Depends(require("production:write"))):
    mo = _mo(db, mid)
    if mo.status != "in_progress":
        raise HTTPException(409, "Stages can only be recorded on an in-progress order")
    if action not in ("start", "complete"):
        raise HTTPException(400, "Action must be 'start' or 'complete'")
    st = next((x for x in mo.stages if x.sequence == seq), None)
    if not st:
        raise HTTPException(404, "Stage not found")
    prev = [x for x in mo.stages if x.sequence < seq]
    if action == "start":
        if st.status != "pending":
            raise HTTPException(409, f"Stage is {st.status}")
        if any(x.status != "done" for x in prev):
            raise HTTPException(409, "Complete the previous stages first")
        st.status, st.started_at = "in_progress", datetime.now(timezone.utc)
    else:
        if st.status != "in_progress":
            raise HTTPException(409, "Only an in-progress stage can be completed")
        st.status, st.completed_at = "done", datetime.now(timezone.utc)
    st.recorded_by = u.id
    if body and body.notes:
        st.notes = body.notes
    audit(db, u, "update", "production_stage", st.id, new={"mo": mo.mo_number, "stage": st.name, "status": st.status})
    commit(db)
    return mo


@router.post("/orders/{mid}/complete", response_model=s.MOOut)
def complete_order(mid: int, body: s.CompleteIn, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    mo = _mo(db, mid)
    if mo.status != "in_progress":
        raise HTTPException(409, "Only in-progress orders can be completed")
    if any(st.status != "done" for st in mo.stages):
        raise HTTPException(409, "All production stages must be completed first")
    wh = db.get(Warehouse, body.warehouse_id)
    if not wh:
        raise HTTPException(400, "Unknown warehouse")
    if body.location_id:
        loc = db.get(StorageLocation, body.location_id)
        if not loc or loc.warehouse_id != wh.id:
            raise HTTPException(400, "Storage location does not belong to the chosen warehouse")
    expiry = body.expiry_date
    if not expiry:
        if not mo.product.shelf_life_months:
            raise HTTPException(400, "Provide an expiry date (the product has no shelf life configured)")
        expiry = add_months(body.mfg_date, mo.product.shelf_life_months)
    if expiry <= body.mfg_date:
        raise HTTPException(400, "Expiry date must be after the manufacturing date")
    if expiry <= date.today():
        raise HTTPException(400, "Expiry date must be in the future")

    by_id = {a.id: a for a in mo.allocations}
    actual = {a.id: a.quantity for a in mo.allocations}
    for c in body.consumption:
        a = by_id.get(c.allocation_id)
        if not a:
            raise HTTPException(400, f"Allocation {c.allocation_id} is not part of this order")
        if c.quantity > a.quantity + 1e-9:
            raise HTTPException(400, f"Cannot consume more than the allocated {a.quantity:g} for batch {a.batch.batch_number}")
        actual[a.id] = c.quantity

    for a in mo.allocations:
        qty = actual[a.id]
        if a.batch.quantity + 1e-9 < qty:
            raise HTTPException(409, f"Batch {a.batch.batch_number} no longer has {qty:g} in stock")
    for a in mo.allocations:
        qty = actual[a.id]
        a.consumed_qty = qty
        if qty > 0:
            a.batch.quantity -= qty
            db.add(InventoryTransaction(batch_id=a.batch_id, material_id=a.batch.material_id, type="issue", quantity=-qty,
                                        reference=mo.mo_number, reason="Consumed in production", user_id=u.id))

    out = MaterialBatch(material_id=mo.product_id, warehouse_id=wh.id, location_id=body.location_id, mfg_date=body.mfg_date,
                        expiry_date=expiry, quantity=body.quantity_produced, status="quarantine")
    db.add(out)
    db.flush()
    out.batch_number = f"B{YEAR()}-{out.id:06d}"
    db.add(InventoryTransaction(batch_id=out.id, material_id=mo.product_id, type="receipt", quantity=body.quantity_produced,
                                reference=mo.mo_number, reason="Production output (quarantined pending QC release)", user_id=u.id))
    mo.output_batch_id = out.id
    mo.quantity_produced, mo.quantity_rejected, mo.quantity_reworked = body.quantity_produced, body.quantity_rejected, body.quantity_reworked
    mo.status, mo.completed_at = "completed", datetime.now(timezone.utc)
    audit(db, u, "update", "manufacturing_order", mo.id, old={"status": "in_progress"},
          new={"status": "completed", "output_batch": out.batch_number, "produced": body.quantity_produced,
               "rejected": body.quantity_rejected, "reworked": body.quantity_reworked})
    commit(db)
    return mo


@router.post("/orders/{mid}/rework-return", response_model=s.MOOut)
def return_rework(mid: int, body: s.ReworkReturnIn, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    """Put reworked product (recorded as quantity_reworked when the order was completed) back into stock after rework.
    It becomes a NEW batch in quarantine, linked to the order's output batch, and must pass QC again before release."""
    mo = _mo(db, mid)
    if mo.status != "completed" or not mo.output_batch_id:
        raise HTTPException(409, "Only completed orders can return reworked product to stock")
    left = (mo.quantity_reworked or 0) - (mo.rework_returned_qty or 0)
    if left <= 1e-9:
        raise HTTPException(409, "No reworked quantity is waiting to be returned to stock")
    if body.quantity > left + 1e-9:
        raise HTTPException(400, f"Only {left:g} of the reworked quantity is still to be returned")
    wh = db.get(Warehouse, body.warehouse_id)
    if not wh:
        raise HTTPException(400, "Unknown warehouse")
    if body.location_id:
        loc = db.get(StorageLocation, body.location_id)
        if not loc or loc.warehouse_id != wh.id:
            raise HTTPException(400, "Storage location does not belong to the chosen warehouse")
    out = db.get(MaterialBatch, mo.output_batch_id)
    if out.expiry_date and out.expiry_date <= date.today():
        raise HTTPException(400, "The original batch has expired; reworked product cannot be returned to stock")
    n = (db.scalar(select(func.count()).select_from(MaterialBatch).where(MaterialBatch.batch_number.like(f"{out.batch_number}-R%"))) or 0) + 1
    nb = MaterialBatch(batch_number=f"{out.batch_number}-R{n}", material_id=mo.product_id, warehouse_id=wh.id,
                       location_id=body.location_id, mfg_date=out.mfg_date, expiry_date=out.expiry_date,
                       quantity=body.quantity, status="quarantine", parent_batch_id=out.id)
    db.add(nb)
    db.flush()
    old = mo.rework_returned_qty or 0
    mo.rework_returned_qty = old + body.quantity
    db.add(InventoryTransaction(batch_id=nb.id, material_id=mo.product_id, type="receipt", quantity=body.quantity,
                                reference=mo.mo_number, user_id=u.id,
                                reason="Reworked product returned to stock (quarantined pending QC re-release)"
                                       + (f": {body.notes}" if body.notes else "")))
    audit(db, u, "update", "manufacturing_order", mo.id, old={"rework_returned_qty": old},
          new={"rework_returned_qty": mo.rework_returned_qty, "new_batch": nb.batch_number, "status": "quarantine"})
    commit(db)
    return mo
