"""Shared stock helpers: reservations and FEFO allocation."""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DispatchItem, DispatchOrder, ManufacturingOrder, MaterialAllocation, MaterialBatch

RESERVING_MO_STATES = ("authorized", "in_progress")


def reserved_by_batch(db: Session, exclude_mo_id: int | None = None) -> dict[int, float]:
    """Quantity of each batch currently reserved: authorized / in-progress manufacturing orders
    plus dispatch orders that are allocated but not yet shipped."""
    out: dict[int, float] = {}
    mo_stmt = (select(MaterialAllocation.batch_id, func.sum(MaterialAllocation.quantity))
               .join(ManufacturingOrder, ManufacturingOrder.id == MaterialAllocation.mo_id)
               .where(ManufacturingOrder.status.in_(RESERVING_MO_STATES))
               .group_by(MaterialAllocation.batch_id))
    if exclude_mo_id:
        mo_stmt = mo_stmt.where(ManufacturingOrder.id != exclude_mo_id)
    for bid, q in db.execute(mo_stmt):
        out[bid] = out.get(bid, 0) + float(q)
    d_stmt = (select(DispatchItem.batch_id, func.sum(DispatchItem.quantity))
              .join(DispatchOrder, DispatchOrder.id == DispatchItem.dispatch_id)
              .where(DispatchOrder.status == "allocated").group_by(DispatchItem.batch_id))
    for bid, q in db.execute(d_stmt):
        out[bid] = out.get(bid, 0) + float(q)
    return out


def fefo_candidates(db: Session, material_id: int, reserved: dict[int, float], min_days_to_expiry: int = 0):
    """Released batches of a material that expire after today + min_days, earliest expiry first,
    with their free (unreserved) quantity."""
    cutoff = date.today() + timedelta(days=min_days_to_expiry)
    batches = db.scalars(
        select(MaterialBatch)
        .where(MaterialBatch.material_id == material_id, MaterialBatch.status == "released",
               MaterialBatch.quantity > 0, MaterialBatch.expiry_date > cutoff)
        .order_by(MaterialBatch.expiry_date, MaterialBatch.id)).all()
    return [(b, b.quantity - reserved.get(b.id, 0)) for b in batches if b.quantity - reserved.get(b.id, 0) > 1e-9]


def fefo_allocate(db: Session, material_id: int, need: float, reserved: dict[int, float], min_days_to_expiry: int = 0):
    """Returns (allocations [(batch, qty)], shortage)."""
    out, left = [], need
    for b, free in fefo_candidates(db, material_id, reserved, min_days_to_expiry):
        if left <= 1e-9:
            break
        take = min(free, left)
        out.append((b, take))
        left -= take
    return out, max(left, 0)


def batch_root(db: Session, b: MaterialBatch) -> MaterialBatch:
    """The original batch a split / rework-return batch descends from (itself if it has no parent)."""
    seen = set()
    while b.parent_batch_id and b.id not in seen:
        seen.add(b.id)
        b = db.get(MaterialBatch, b.parent_batch_id)
    return b


def batch_family(db: Session, root_id: int) -> list[int]:
    """Ids of a batch and every batch split or reworked from it, so recalls follow the whole lot."""
    ids, frontier = [root_id], [root_id]
    while frontier:
        kids = [k for k in db.scalars(select(MaterialBatch.id).where(MaterialBatch.parent_batch_id.in_(frontier))) if k not in ids]
        ids += kids
        frontier = kids
    return ids


def find_batch_by_code(db: Session, code: str, allow_supplier_batch: bool = False) -> MaterialBatch | None:
    """Resolve a scanned code to a batch. Scanners often add whitespace / a line break, and case should not matter.
    Optionally fall back to the supplier's batch number when it identifies exactly one batch."""
    code = (code or "").strip()
    if not code:
        return None
    b = db.scalar(select(MaterialBatch).where(func.lower(MaterialBatch.batch_number) == code.lower()))
    if b or not allow_supplier_batch:
        return b
    rows = db.scalars(select(MaterialBatch).where(func.lower(MaterialBatch.supplier_batch_no) == code.lower()).limit(2)).all()
    return rows[0] if len(rows) == 1 else None


DEFAULT_SETTINGS = {"near_expiry_days": 90, "require_scan_on_dispatch": 0, "esign_inspections": 0, "esign_documents": 0, "esign_training": 0, "esign_recalls": 0}


def get_setting_int(db: Session, key: str) -> int:
    from app.models import SystemSetting
    row = db.get(SystemSetting, key)
    try:
        return int(row.value) if row else DEFAULT_SETTINGS[key]
    except ValueError:
        return DEFAULT_SETTINGS[key]
