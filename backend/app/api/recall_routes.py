"""Recall execution: from "this batch is bad" to a closed, documented recall.

1. A recall is created from any batch. The system works out the affected batches (the whole lot family, and for a raw-material lot every finished batch
   made from it) and everything shipped to customers - a snapshot, refreshable while the recall is still a draft.
2. Approval goes through the approval-workflow engine (entity type "recall", so it can be multi-step and signed).
3. On approval the affected stock is put on a "recalled" hold (nothing can be dispatched, inspected or released) and unshipped dispatch orders that
   include it are cancelled.
4. Customers are notified (a notice letter per customer), acknowledge, and report what they return / destroyed / cannot recover. Returns go back into
   stock, on hold, with a ledger entry.
5. The stock we hold is dispositioned (destroy / keep on hold / back to quarantine for QC re-test), the regulator notification is recorded, and the recall
   is closed with an effectiveness check (optionally e-signed). A report PDF documents everything.
"""
import io
from datetime import date, datetime, timezone
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import approvals, emailer, esign
from app.api.deps import audit, current_user, require
from app.api.routes import commit
from app.api.trace_routes import trace_batch
from app.db.session import get_db
from app.models import (Customer, DispatchOrder, ElectronicSignature, InventoryTransaction, ManufacturingOrder, MaterialAllocation, MaterialBatch,
                        Recall, RecallBatch, RecallCustomer, RecallEvent, RecallShipment, User)
from app.services import batch_family, batch_root, reserved_by_batch

router = APIRouter(prefix="/api/recalls", tags=["recalls"])
OPEN = ("pending_approval", "in_progress")
EPS = 1e-9
COMPANY = "PharmaERP"


# ---------------------------------------------------------------- helpers
def _get(db: Session, rid: int) -> Recall:
    r = db.get(Recall, rid)
    if not r:
        raise HTTPException(404, "Recall not found")
    return r


def _event(r: Recall, u: User | None, event: str, detail: str | None = None) -> None:
    r.events.append(RecallEvent(user_id=u.id if u else None, event=event, detail=(detail or "")[:500] or None))


def _outstanding(s: RecallShipment) -> float:
    return max(round(s.shipped_qty - s.returned_qty - s.destroyed_qty - s.unrecoverable_qty, 6), 0.0)


def _in_progress(r: Recall) -> None:
    if r.status != "in_progress":
        raise HTTPException(409, f"This recall is {r.status.replace('_', ' ')}; the action is only possible while it is in progress")


# ---------------------------------------------------------------- impact
def compute_impact(db: Session, origin_id: int) -> dict:
    """Affected batches and shipments for a recall that starts at `origin_id`. Pure read."""
    origin = db.get(MaterialBatch, origin_id)
    if not origin:
        raise HTTPException(404, "Batch not found")
    tr = trace_batch(origin_id, db, None)  # the same lot-family / downstream logic the Traceability page uses
    affected_ids = [x["id"] for x in tr["recall"]["affected_finished_batches"]]
    source_ids = [] if origin.material.is_finished_product else batch_family(db, batch_root(db, origin).id)
    ids = list(dict.fromkeys(source_ids + affected_ids))
    batches = {b.id: b for b in db.scalars(select(MaterialBatch).where(MaterialBatch.id.in_(ids)))}
    rows = [{"batch_id": i, "role": "source" if i in source_ids and i not in affected_ids else "affected", "batch": batches[i]} for i in ids]
    ship: dict[tuple[int, int], dict] = {}
    for d in tr["dispatches"]:
        if d["batch_id"] not in affected_ids:
            continue
        s = ship.setdefault((d["customer_id"], d["batch_id"]), {"customer_id": d["customer_id"], "batch_id": d["batch_id"], "qty": 0.0, "dispatches": []})
        s["qty"] += float(d["quantity"])
        if d["dispatch_number"] not in s["dispatches"]:
            s["dispatches"].append(d["dispatch_number"])
    allocated = sorted({o.dispatch_number for o in db.scalars(select(DispatchOrder).where(DispatchOrder.status == "allocated")) if any(i.batch_id in ids for i in o.items)})
    orders = sorted({m.mo_number for m in db.scalars(select(ManufacturingOrder).where(ManufacturingOrder.status.in_(("authorized", "in_progress"))))
                     if any(a.batch_id in ids for a in m.allocations)})
    return {"origin": origin, "rows": rows, "shipments": list(ship.values()), "allocated_dispatches": allocated, "open_orders": orders}


def _impact_out(db: Session, imp: dict) -> dict:
    custs = {c.id: c for c in db.scalars(select(Customer).where(Customer.id.in_({s["customer_id"] for s in imp["shipments"]} or {0})))}
    by_c: dict[int, dict] = {}
    bn = {r["batch_id"]: r["batch"].batch_number for r in imp["rows"]}
    for s in imp["shipments"]:
        c = custs[s["customer_id"]]
        e = by_c.setdefault(c.id, {"customer_id": c.id, "code": c.code, "name": c.name, "email": c.email, "shipments": [], "total": 0.0})
        e["shipments"].append({"batch_id": s["batch_id"], "batch_number": bn[s["batch_id"]], "shipped_qty": s["qty"], "dispatches": s["dispatches"]})
        e["total"] += s["qty"]
    return {
        "origin": {"id": imp["origin"].id, "batch_number": imp["origin"].batch_number, "material": f"{imp['origin'].material.code} - {imp['origin'].material.name}"},
        "batches": [{"batch_id": r["batch_id"], "batch_number": r["batch"].batch_number, "role": r["role"], "material": f"{r['batch'].material.code} - {r['batch'].material.name}",
                     "status": r["batch"].status, "quantity": r["batch"].quantity, "unit": r["batch"].material.unit, "expiry_date": r["batch"].expiry_date,
                     "finished": r["batch"].material.is_finished_product} for r in imp["rows"]],
        "customers": list(by_c.values()),
        "totals": {"batches": len(imp["rows"]), "customers": len(by_c), "shipped": sum(s["qty"] for s in imp["shipments"]),
                   "in_stock": sum(r["batch"].quantity for r in imp["rows"])},
        "allocated_dispatches": imp["allocated_dispatches"], "open_orders": imp["open_orders"],
    }


@router.get("/impact")
def impact(batch_id: int, db: Session = Depends(get_db), _: User = Depends(require("recall:read"))):
    """Preview: what a recall starting at this batch would cover (nothing is created)."""
    return _impact_out(db, compute_impact(db, batch_id))


def _fill(db: Session, r: Recall, imp: dict) -> None:
    r.batches.extend(RecallBatch(batch_id=x["batch_id"], role=x["role"], status_before=x["batch"].status, qty_at_start=x["batch"].quantity) for x in imp["rows"])
    by_c: dict[int, list] = {}
    for s in imp["shipments"]:
        by_c.setdefault(s["customer_id"], []).append(s)
    r.customers.extend(RecallCustomer(customer_id=cid, shipments=[RecallShipment(batch_id=s["batch_id"], shipped_qty=s["qty"], dispatch_numbers=", ".join(s["dispatches"])[:300])
                                                                    for s in ss]) for cid, ss in by_c.items())


# ---------------------------------------------------------------- detail
def _detail(db: Session, r: Recall) -> dict:
    names = approvals._names(db, [r.created_by, r.closed_by] + [e.user_id for e in r.events] + [b.disposition_by for b in r.batches]
                             + [c.notified_by for c in r.customers])
    batches, tot = [], {"shipped": 0.0, "returned": 0.0, "destroyed": 0.0, "unrecoverable": 0.0}
    for b in r.batches:
        batches.append({"id": b.id, "batch_id": b.batch_id, "batch_number": b.batch.batch_number, "role": b.role, "unit": b.batch.material.unit,
                        "material": f"{b.batch.material.code} - {b.batch.material.name}", "status_before": b.status_before, "qty_at_start": b.qty_at_start,
                        "current_qty": b.batch.quantity, "current_status": b.batch.status, "disposition": b.disposition, "disposition_note": b.disposition_note,
                        "disposition_by": names.get(b.disposition_by), "disposition_at": b.disposition_at, "expiry_date": b.batch.expiry_date})
    customers = []
    for c in r.customers:
        ships = [{"id": s.id, "batch_id": s.batch_id, "batch_number": s.batch.batch_number, "shipped_qty": s.shipped_qty, "dispatch_numbers": s.dispatch_numbers,
                  "returned_qty": s.returned_qty, "destroyed_qty": s.destroyed_qty, "unrecoverable_qty": s.unrecoverable_qty, "outstanding": _outstanding(s),
                  "note": s.note, "unit": s.batch.material.unit} for s in c.shipments]
        for s in c.shipments:
            tot["shipped"] += s.shipped_qty
            tot["returned"] += s.returned_qty
            tot["destroyed"] += s.destroyed_qty
            tot["unrecoverable"] += s.unrecoverable_qty
        customers.append({"id": c.id, "customer_id": c.customer_id, "code": c.customer.code, "name": c.customer.name, "email": c.customer.email,
                          "status": c.status, "notify_method": c.notify_method, "notified_at": c.notified_at, "notified_by": names.get(c.notified_by),
                          "notify_note": c.notify_note, "acknowledged_at": c.acknowledged_at, "shipments": ships,
                          "shipped": sum(s["shipped_qty"] for s in ships), "outstanding": sum(s["outstanding"] for s in ships)})
    accounted = tot["returned"] + tot["destroyed"] + tot["unrecoverable"]
    blockers = _blockers(r)
    return {
        "id": r.id, "recall_number": r.recall_number, "title": r.title, "reason": r.reason, "classification": r.classification, "status": r.status,
        "origin": {"id": r.origin_batch_id, "batch_number": r.origin_batch.batch_number, "material": f"{r.origin_batch.material.code} - {r.origin_batch.material.name}"},
        "created_by": r.created_by, "created_by_name": names.get(r.created_by), "created_at": r.created_at, "started_at": r.started_at, "notes": r.notes,
        "authority": {"notified_on": r.authority_notified_on, "reference": r.authority_reference, "notes": r.authority_notes},
        "effectiveness_notes": r.effectiveness_notes, "closed_by_name": names.get(r.closed_by), "closed_at": r.closed_at,
        "batches": batches, "customers": customers,
        "events": [{"at": e.created_at, "user": names.get(e.user_id), "event": e.event, "detail": e.detail} for e in r.events],
        "totals": {**tot, "outstanding": max(tot["shipped"] - accounted, 0.0), "accounted_pct": round(100 * accounted / tot["shipped"], 1) if tot["shipped"] else None,
                   "customers": len(customers), "customers_notified": sum(c["status"] != "pending" for c in customers),
                   "customers_accounted": sum(c["status"] == "accounted" for c in customers), "stock_on_hand": sum(b["current_qty"] for b in batches)},
        "close_blockers": blockers, "can_close": r.status == "in_progress" and not blockers,
    }


def _blockers(r: Recall) -> list[str]:
    if r.status != "in_progress":
        return []
    out = []
    pending = [c.customer.name for c in r.customers if c.status == "pending"]
    if pending:
        out.append(f"Customers not yet notified: {', '.join(pending)}")
    open_ship = [f"{c.customer.name} / {s.batch.batch_number} ({_outstanding(s):g})" for c in r.customers for s in c.shipments if _outstanding(s) > EPS]
    if open_ship:
        out.append("Quantities not yet accounted for: " + "; ".join(open_ship))
    undisposed = [b.batch.batch_number for b in r.batches if b.disposition == "pending" and b.batch.quantity > EPS]
    if undisposed:
        out.append(f"Stock without a disposition (destroy / hold / re-test): {', '.join(undisposed)}")
    if r.classification in ("I", "II") and not r.authority_notified_on:
        out.append(f"A Class {r.classification} recall must be reported to the regulatory authority (record it first)")
    return out


@router.get("")
def list_recalls(status: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("recall:read"))):
    stmt = select(Recall).order_by(Recall.id.desc())
    if status:
        stmt = stmt.where(Recall.status == status)
    out = []
    for r in db.scalars(stmt):
        shipped = sum(s.shipped_qty for c in r.customers for s in c.shipments)
        out.append({"id": r.id, "recall_number": r.recall_number, "title": r.title, "classification": r.classification, "status": r.status,
                    "origin_batch": r.origin_batch.batch_number, "created_at": r.created_at, "batches": len(r.batches), "customers": len(r.customers),
                    "shipped": shipped, "outstanding": sum(_outstanding(s) for c in r.customers for s in c.shipments)})
    return out


@router.get("/{rid}")
def get_recall(rid: int, db: Session = Depends(get_db), _: User = Depends(require("recall:read"))):
    return _detail(db, _get(db, rid))


# ---------------------------------------------------------------- create / edit / submit
class RecallIn(BaseModel):
    origin_batch_id: int
    title: str = Field(min_length=3, max_length=150)
    reason: str = Field(min_length=10, max_length=1000)
    classification: Literal["I", "II", "III"]
    notes: str | None = Field(default=None, max_length=500)


class RecallEdit(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=150)
    reason: str | None = Field(default=None, min_length=10, max_length=1000)
    classification: Literal["I", "II", "III"] | None = None
    notes: str | None = Field(default=None, max_length=500)


def _check_not_in_other_recall(db: Session, batch_ids: list[int], exclude: int | None = None) -> None:
    rows = db.execute(select(Recall.recall_number, RecallBatch.batch_id).join(RecallBatch, RecallBatch.recall_id == Recall.id)
                      .where(Recall.status.in_(OPEN), RecallBatch.batch_id.in_(batch_ids), Recall.id != (exclude or 0))).all()
    if rows:
        raise HTTPException(409, f"Batch(es) already covered by recall {rows[0][0]}; finish or cancel that recall first")


@router.post("")
def create_recall(body: RecallIn, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    imp = compute_impact(db, body.origin_batch_id)
    _check_not_in_other_recall(db, [x["batch_id"] for x in imp["rows"]])
    r = Recall(title=body.title.strip(), reason=body.reason.strip(), classification=body.classification, origin_batch_id=body.origin_batch_id,
               created_by=u.id, notes=body.notes)
    _fill(db, r, imp)
    db.add(r)
    db.flush()
    r.recall_number = f"RCL-{datetime.now().year}-{r.id:05d}"
    _event(r, u, "created", f"from batch {imp['origin'].batch_number}: {len(imp['rows'])} batch(es), {len(r.customers)} customer(s)")
    audit(db, u, "create", "recall", r.id, new={"number": r.recall_number, "class": r.classification, "origin": imp["origin"].batch_number})
    commit(db)
    return _detail(db, r)


@router.put("/{rid}")
def edit_recall(rid: int, body: RecallEdit, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    r = _get(db, rid)
    if r.status != "draft":
        raise HTTPException(409, "Only a draft recall can be edited")
    old = {k: getattr(r, k) for k in ("title", "reason", "classification", "notes")}
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(r, k, v.strip() if isinstance(v, str) else v)
    audit(db, u, "update", "recall", r.id, old=old, new=body.model_dump(exclude_none=True))
    commit(db)
    return _detail(db, r)


@router.post("/{rid}/refresh")
def refresh_impact(rid: int, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    """Re-compute the affected batches and shipments (a draft only - once approved the scope is fixed)."""
    r = _get(db, rid)
    if r.status != "draft":
        raise HTTPException(409, "The scope of a recall can only be refreshed while it is a draft")
    imp = compute_impact(db, r.origin_batch_id)
    _check_not_in_other_recall(db, [x["batch_id"] for x in imp["rows"]], exclude=r.id)
    r.batches.clear()
    r.customers.clear()
    db.flush()
    _fill(db, r, imp)
    _event(r, u, "scope_refreshed", f"{len(imp['rows'])} batch(es), {len(r.customers)} customer(s)")
    commit(db)
    return _detail(db, r)


@router.post("/{rid}/submit")
def submit(rid: int, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    r = _get(db, rid)
    if r.status != "draft":
        raise HTTPException(409, f"Only a draft can be submitted (current: {r.status})")
    if not r.batches:
        raise HTTPException(400, "The recall covers no batches")
    _check_not_in_other_recall(db, [b.batch_id for b in r.batches], exclude=r.id)
    r.status = "pending_approval"
    _event(r, u, "submitted", "sent for approval")
    audit(db, u, "submit", "recall", r.id, old={"status": "draft"}, new={"status": "pending_approval"})
    commit(db)
    return _detail(db, r)


@router.post("/{rid}/cancel")
def cancel(rid: int, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    r = _get(db, rid)
    if r.status not in ("draft", "pending_approval"):
        raise HTTPException(409, "Only a draft or pending recall can be cancelled; an approved recall must be completed and closed")
    old = r.status
    r.status = "cancelled"
    approvals.cancel_open(db, "recall", r.id)
    _event(r, u, "cancelled")
    audit(db, u, "cancel", "recall", r.id, old={"status": old}, new={"status": "cancelled"})
    commit(db)
    return _detail(db, r)


# ---------------------------------------------------------------- approval -> initiation
def _initiate(db: Session, r: Recall, u: User) -> None:
    """The recall is approved: put every affected batch on recall hold and cancel unshipped orders that include it."""
    held = []
    for rb in r.batches:
        b = rb.batch
        rb.status_before, rb.qty_at_start = b.status, b.quantity
        if b.status != "recalled":
            old = b.status
            b.status = "recalled"
            db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="status_change", quantity=0, user_id=u.id,
                                        reference=r.recall_number, reason=f"{old} -> recalled (recall {r.recall_number})"))
            audit(db, u, "update", "material_batch", b.id, old={"status": old}, new={"status": "recalled", "recall": r.recall_number})
            held.append(b.batch_number)
    ids = {rb.batch_id for rb in r.batches}
    cancelled = []
    for o in db.scalars(select(DispatchOrder).where(DispatchOrder.status == "allocated")):
        if any(i.batch_id in ids for i in o.items):
            o.status = "cancelled"
            cancelled.append(o.dispatch_number)
            audit(db, u, "update", "dispatch_order", o.id, old={"status": "allocated"}, new={"status": "cancelled", "reason": f"recall {r.recall_number}"})
    r.status, r.started_at = "in_progress", datetime.now(timezone.utc)
    _event(r, u, "initiated", f"{len(held)} batch(es) put on recall hold" + (f"; unshipped dispatch order(s) cancelled: {', '.join(cancelled)}" if cancelled else ""))
    audit(db, u, "approve", "recall", r.id, old={"status": "pending_approval"}, new={"status": "in_progress", "held": held, "cancelled_dispatches": cancelled})


def _decide(db: Session, rid: int, u: User, action: str, body: esign.SignIn | None) -> dict:
    r = _get(db, rid)
    if r.status != "pending_approval":
        raise HTTPException(409, f"Cannot {action} a recall in status '{r.status.replace('_', ' ')}'")
    out = approvals.decide(db, u, "recall", r.id, action=action, comment=body.comment if body else None, require_comment=True,
                           password=body.password if body else None)
    if out.rejected:
        r.status = "rejected"
        _event(r, u, "rejected", body.comment if body else None)
        audit(db, u, "reject", "recall", r.id, old={"status": "pending_approval"}, new={"status": "rejected", "comment": body.comment if body else None})
    elif out.completed:
        _initiate(db, r, u)
    else:
        _event(r, u, "approval_step", f"{out.step['name']} approved ({len(out.request.steps)} step(s) in total)")
    commit(db)
    return _detail(db, r)


@router.post("/{rid}/approve")
def approve(rid: int, body: esign.SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _decide(db, rid, u, "approve", body)


@router.post("/{rid}/reject")
def reject(rid: int, body: esign.SignIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _decide(db, rid, u, "reject", body)


# ---------------------------------------------------------------- customers: notice, notify, acknowledge, responses
def _rc(r: Recall, cid: int) -> RecallCustomer:
    rc = next((c for c in r.customers if c.id == cid), None)
    if not rc:
        raise HTTPException(404, "Customer not part of this recall")
    return rc


def _notice_text(r: Recall, rc: RecallCustomer) -> tuple[str, str]:
    lines = [f"Dear {rc.customer.contact_person or rc.customer.name},", "",
             f"PRODUCT RECALL - Class {r.classification} - reference {r.recall_number}", "",
             f"We are recalling the product batch(es) below, which we supplied to {rc.customer.name}.", ""]
    for s in rc.shipments:
        lines.append(f"- {s.batch.material.code} {s.batch.material.name}, batch {s.batch.batch_number}, expiry {s.batch.expiry_date or '-'}: "
                     f"{s.shipped_qty:g} {s.batch.material.unit} supplied ({s.dispatch_numbers or 'dispatch records'})")
    lines += ["", f"Reason: {r.reason}", "", "What you must do:", "1. Stop using, selling and supplying these batches immediately.",
              "2. Quarantine all remaining stock of them and keep it separate.", "3. Tell us if you passed any on to others, and to whom.",
              f"4. Reply quoting {r.recall_number}: quantity still in stock, quantity you can return, quantity destroyed, and quantity already used or sold on.",
              "5. Wait for our instructions on returning or destroying the stock.", "", f"{COMPANY} Quality Assurance"]
    return f"[{COMPANY}] PRODUCT RECALL {r.recall_number} - action required", "\n".join(lines)


def _pdf(story_builder, title: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * 2.83, rightMargin=18 * 2.83, topMargin=16 * 2.83, bottomMargin=16 * 2.83, title=title, pageCompression=0)
    doc.build(story_builder())
    return buf.getvalue()


def _styles():
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    ss = getSampleStyleSheet()
    return colors, ss, {"h1": ParagraphStyle("h1", parent=ss["Heading1"], fontSize=17, spaceAfter=6),
                        "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=3),
                        "p": ParagraphStyle("p", parent=ss["BodyText"], fontSize=9.5, leading=13),
                        "small": ParagraphStyle("small", parent=ss["BodyText"], fontSize=8, leading=10)}


def _table(rows, widths=None, header=True):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle
    st = _styles()[2]["small"]
    data = [[Paragraph(escape(str(c if c is not None else "")), st) for c in row] for row in rows]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")))
    t.setStyle(TableStyle(style))
    return t


@router.get("/{rid}/customers/{cid}/notice.pdf")
def notice_pdf(rid: int, cid: int, db: Session = Depends(get_db), _: User = Depends(require("recall:read"))):
    """The recall notice for one customer: what they received, why, and what they must do."""
    from reportlab.platypus import Paragraph, Spacer
    r = _get(db, rid)
    rc = _rc(r, cid)
    colors, ss, st = _styles()

    def story():
        s = [Paragraph(f"PRODUCT RECALL NOTICE - CLASS {r.classification}", st["h1"]),
             Paragraph(f"Reference <b>{escape(r.recall_number or '')}</b> &nbsp;&nbsp; Date: {date.today()}", st["p"]), Spacer(1, 6),
             Paragraph(f"<b>To:</b> {escape(rc.customer.name)} ({escape(rc.customer.code)})<br/>{escape(rc.customer.address or '')}<br/>"
                       f"Attention: {escape(rc.customer.contact_person or '')}", st["p"]), Spacer(1, 6),
             Paragraph("We are recalling the batch(es) below, which we supplied to you. Please act on this notice immediately.", st["p"]), Spacer(1, 4),
             _table([["Product", "Batch", "Expiry", "Quantity supplied to you", "Dispatch(es)"]] +
                    [[f"{x.batch.material.code} {x.batch.material.name}", x.batch.batch_number, x.batch.expiry_date, f"{x.shipped_qty:g} {x.batch.material.unit}", x.dispatch_numbers]
                     for x in rc.shipments], widths=[130, 80, 60, 90, 120]),
             Paragraph("Reason for the recall", st["h2"]), Paragraph(escape(r.reason), st["p"]), Paragraph("What you must do", st["h2"])]
        for line in ["Stop using, selling and supplying these batches immediately.", "Quarantine all remaining stock of them and keep it separate.",
                     "Tell us if you passed any on to others, and to whom.",
                     f"Reply quoting <b>{escape(r.recall_number or '')}</b>: quantity still in stock, quantity you can return, quantity destroyed, quantity already used or sold on.",
                     "Wait for our instructions on returning or destroying the stock."]:
            s.append(Paragraph("&bull; " + line, st["p"]))
        s += [Spacer(1, 10), Paragraph(f"{COMPANY} - Quality Assurance", st["p"])]
        return s

    return Response(content=_pdf(story, f"Recall notice {r.recall_number}"), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="recall-notice-{r.recall_number}-{rc.customer.code}.pdf"'})


class NotifyIn(BaseModel):
    method: Literal["email", "phone", "letter", "visit"]
    note: str | None = Field(default=None, max_length=300)


@router.post("/{rid}/customers/{cid}/notify")
def notify_customer(rid: int, cid: int, body: NotifyIn, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    """Record that the customer was told (phone / letter / visit), or send the notice by e-mail if the server is set up for it.
    Nothing is marked as notified unless it really was."""
    r = _get(db, rid)
    _in_progress(r)
    rc = _rc(r, cid)
    if body.method == "email":
        if not rc.customer.email:
            raise HTTPException(400, "This customer has no e-mail address on file")
        if not emailer.is_configured():
            raise HTTPException(409, "E-mail is not configured on the server, so nothing could be sent. Print the notice and choose letter / phone, or configure SMTP.")
        subject, text = _notice_text(r, rc)
        try:
            from email.message import EmailMessage
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = emailer.settings.SMTP_FROM, rc.customer.email, subject
            msg.set_content(text)
            emailer._send(msg)
        except Exception as e:  # nothing was delivered: do not mark the customer as notified
            raise HTTPException(502, f"The e-mail could not be sent: {type(e).__name__}")
    again = rc.status != "pending"
    rc.notify_method, rc.notified_at, rc.notified_by, rc.notify_note = body.method, datetime.now(timezone.utc), u.id, body.note
    if rc.status == "pending":
        rc.status = "notified"
    _event(r, u, "customer_notified" if not again else "customer_renotified", f"{rc.customer.name} by {body.method}" + (f": {body.note}" if body.note else ""))
    audit(db, u, "notify", "recall", r.id, new={"customer": rc.customer.code, "method": body.method})
    commit(db)
    return _detail(db, r)


class AckIn(BaseModel):
    note: str | None = Field(default=None, max_length=300)


@router.post("/{rid}/customers/{cid}/acknowledge")
def acknowledge_customer(rid: int, cid: int, body: AckIn | None = None, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    r = _get(db, rid)
    _in_progress(r)
    rc = _rc(r, cid)
    if rc.status == "pending":
        raise HTTPException(409, "Notify the customer first")
    if rc.status == "notified":
        rc.status = "acknowledged"
    rc.acknowledged_at = rc.acknowledged_at or datetime.now(timezone.utc)
    _event(r, u, "customer_acknowledged", f"{rc.customer.name}" + (f": {body.note}" if body and body.note else ""))
    commit(db)
    return _detail(db, r)


class ResponseIn(BaseModel):
    """Cumulative totals reported by the customer for this shipment."""
    returned_qty: float = Field(ge=0)
    destroyed_qty: float = Field(default=0, ge=0)
    unrecoverable_qty: float = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=300)


@router.post("/{rid}/shipments/{sid}/response")
def record_response(rid: int, sid: int, body: ResponseIn, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    """What a customer reports for one batch: returned (comes back into our stock, on hold), destroyed at their site, or unrecoverable (used / sold on)."""
    r = _get(db, rid)
    _in_progress(r)
    rc, s = next(((c, x) for c in r.customers for x in c.shipments if x.id == sid), (None, None))
    if not s:
        raise HTTPException(404, "Shipment not part of this recall")
    if rc.status == "pending":
        raise HTTPException(409, "Notify the customer first")
    if body.returned_qty + body.destroyed_qty + body.unrecoverable_qty > s.shipped_qty + EPS:
        raise HTTPException(400, f"Returned + destroyed + unrecoverable cannot exceed the {s.shipped_qty:g} that was shipped")
    if body.returned_qty < s.returned_qty - EPS:
        raise HTTPException(400, f"Returned quantity cannot go down (already received {s.returned_qty:g}); correct stock with an adjustment")
    if body.unrecoverable_qty > EPS and len((body.note or s.note or "").strip()) < 3:
        raise HTTPException(400, "Explain in the note why the unrecoverable quantity cannot be recovered")
    delta = round(body.returned_qty - s.returned_qty, 6)
    if delta > EPS:  # goods physically come back: into the batch, on recall hold
        b = s.batch
        b.quantity = round(b.quantity + delta, 6)
        if b.status != "recalled":
            b.status = "recalled"
        db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="receipt", quantity=delta, user_id=u.id, reference=r.recall_number,
                                    reason=f"Recall return from {rc.customer.name} (on recall hold)"))
        audit(db, u, "update", "material_batch", b.id, new={"recall_return": delta, "from": rc.customer.code, "recall": r.recall_number})
        rb = next((x for x in r.batches if x.batch_id == b.id), None)
        if rb and rb.disposition != "pending":  # new stock arrived after a decision: decide again
            rb.disposition, rb.disposition_note = "pending", f"reset: {delta:g} returned after '{rb.disposition}'"
            _event(r, u, "disposition_reset", f"{b.batch_number}: returned stock needs a new disposition")
    s.returned_qty, s.destroyed_qty, s.unrecoverable_qty = body.returned_qty, body.destroyed_qty, body.unrecoverable_qty
    if body.note is not None:
        s.note = body.note
    if all(_outstanding(x) <= EPS for x in rc.shipments):
        rc.status = "accounted"
    elif rc.status == "accounted":
        rc.status = "acknowledged" if rc.acknowledged_at else "notified"
    _event(r, u, "customer_response", f"{rc.customer.name} / {s.batch.batch_number}: returned {s.returned_qty:g}, destroyed {s.destroyed_qty:g}, "
                                      f"unrecoverable {s.unrecoverable_qty:g} of {s.shipped_qty:g}")
    audit(db, u, "update", "recall", r.id, new={"shipment": sid, "returned": s.returned_qty, "destroyed": s.destroyed_qty, "unrecoverable": s.unrecoverable_qty})
    commit(db)
    return _detail(db, r)


# ---------------------------------------------------------------- our own stock, authority, closure
class DispositionIn(BaseModel):
    action: Literal["destroy", "hold", "requalify"]
    reason: str | None = Field(default=None, max_length=300)


@router.post("/{rid}/batches/{rbid}/disposition")
def disposition(rid: int, rbid: int, body: DispositionIn, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    """Decide what happens to the recalled stock we hold: destroy it, keep it on hold, or send it back to quarantine for a QC re-test
    (re-test needs recall:approve; it never releases anything directly)."""
    r = _get(db, rid)
    _in_progress(r)
    rb = next((x for x in r.batches if x.id == rbid), None)
    if not rb:
        raise HTTPException(404, "Batch not part of this recall")
    b = rb.batch
    if body.action in ("destroy", "requalify") and len((body.reason or "").strip()) < 3:
        raise HTTPException(400, "A reason is required")
    if body.action == "requalify" and not (u.is_superuser or "recall:approve" in u.permission_codes):
        raise HTTPException(403, "Only someone who can approve recalls may send recalled stock back for re-testing")
    if body.action == "destroy":
        if reserved_by_batch(db).get(b.id, 0) > EPS:
            raise HTTPException(409, "This batch is reserved by a manufacturing order; resolve that first")
        qty = b.quantity
        if qty > EPS:
            b.quantity = 0
            db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="adjustment", quantity=-qty, user_id=u.id, reference=r.recall_number,
                                        reason=f"Recall destruction: {body.reason.strip()}"))
            audit(db, u, "update", "material_batch", b.id, old={"quantity": qty}, new={"quantity": 0, "reason": "recall destruction", "recall": r.recall_number})
    elif body.action == "requalify":
        if b.status != "recalled":
            raise HTTPException(409, f"Batch is {b.status}, not on recall hold")
        b.status = "quarantine"
        db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="status_change", quantity=0, user_id=u.id, reference=r.recall_number,
                                    reason=f"recalled -> quarantine for QC re-test: {body.reason.strip()}"))
        audit(db, u, "update", "material_batch", b.id, old={"status": "recalled"}, new={"status": "quarantine", "recall": r.recall_number})
    rb.disposition = {"destroy": "destroyed", "hold": "held", "requalify": "requalify"}[body.action]
    rb.disposition_by, rb.disposition_at, rb.disposition_note = u.id, datetime.now(timezone.utc), (body.reason or "").strip() or None
    _event(r, u, f"batch_{rb.disposition}", f"{b.batch_number}" + (f": {body.reason.strip()}" if body.reason else ""))
    commit(db)
    return _detail(db, r)


class AuthorityIn(BaseModel):
    notified_on: date
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)


@router.post("/{rid}/authority")
def authority(rid: int, body: AuthorityIn, db: Session = Depends(get_db), u: User = Depends(require("recall:write"))):
    """Record that the regulatory authority was informed (date, their reference)."""
    r = _get(db, rid)
    if r.status not in ("in_progress", "pending_approval"):
        raise HTTPException(409, "The authority notification is recorded while the recall is pending or in progress")
    if body.notified_on > date.today():
        raise HTTPException(400, "The notification date cannot be in the future")
    r.authority_notified_on, r.authority_reference, r.authority_notes = body.notified_on, body.reference, body.notes
    _event(r, u, "authority_notified", f"{body.notified_on}" + (f", ref {body.reference}" if body.reference else ""))
    audit(db, u, "update", "recall", r.id, new={"authority_notified_on": str(body.notified_on), "reference": body.reference})
    commit(db)
    return _detail(db, r)


class CloseIn(BaseModel):
    effectiveness_notes: str = Field(min_length=10, max_length=1000)
    password: str | None = Field(default=None, max_length=200)


@router.post("/{rid}/close")
def close(rid: int, body: CloseIn, db: Session = Depends(get_db), u: User = Depends(require("recall:approve"))):
    """Close the recall once everything is accounted for. Needs recall:approve and someone other than the person who raised it."""
    r = _get(db, rid)
    _in_progress(r)
    if r.created_by == u.id and not u.is_superuser:
        raise HTTPException(403, "Segregation of duties: the person who raised the recall cannot close it")
    blockers = _blockers(r)
    if blockers:
        raise HTTPException(409, "The recall cannot be closed yet: " + " | ".join(blockers))
    if esign.required(db, "recall") or body.password:
        esign.sign(db, u, password=body.password, entity_type="recall", entity_id=r.id, label=r.recall_number, comment=body.effectiveness_notes,
                   meaning="Recall closed - effectiveness verified")
    r.status, r.closed_by, r.closed_at, r.effectiveness_notes = "closed", u.id, datetime.now(timezone.utc), body.effectiveness_notes.strip()
    _event(r, u, "closed", body.effectiveness_notes.strip())
    audit(db, u, "close", "recall", r.id, old={"status": "in_progress"}, new={"status": "closed"})
    commit(db)
    return _detail(db, r)


@router.get("/{rid}/report.pdf")
def report_pdf(rid: int, db: Session = Depends(get_db), _: User = Depends(require("recall:read"))):
    """The recall report: scope, timeline, accountability per customer, stock disposition, authority notification, closure and signatures."""
    from reportlab.platypus import Paragraph, Spacer
    r = _get(db, rid)
    d = _detail(db, r)
    sigs = [esign.manifest(s) for s in db.scalars(select(ElectronicSignature).where(ElectronicSignature.entity_type == "recall", ElectronicSignature.entity_id == r.id))]
    colors, ss, st = _styles()
    t = d["totals"]
    day = lambda v: str(v)[:10] if v else "-"

    def story():
        s = [Paragraph(f"RECALL REPORT {escape(r.recall_number or '')}", st["h1"]),
             Paragraph(f"<b>{escape(r.title)}</b> - Class {r.classification} - status: <b>{r.status.replace('_', ' ').upper()}</b><br/>"
                       f"Raised by {escape(d['created_by_name'] or '')} on {day(r.created_at)}; initiated {day(r.started_at)}; closed {day(r.closed_at)}"
                       + (f" by {escape(d['closed_by_name'])}" if d["closed_by_name"] else ""), st["p"]),
             Paragraph("Reason", st["h2"]), Paragraph(escape(r.reason), st["p"]),
             Paragraph("Origin", st["h2"]), Paragraph(f"Batch {escape(d['origin']['batch_number'])} - {escape(d['origin']['material'])}", st["p"]),
             Paragraph("Effectiveness", st["h2"]),
             Paragraph(f"Shipped to customers: <b>{t['shipped']:g}</b> - returned {t['returned']:g}, destroyed at customer {t['destroyed']:g}, unrecoverable {t['unrecoverable']:g}; "
                       f"outstanding <b>{t['outstanding']:g}</b>. Accounted for: <b>{t['accounted_pct'] if t['accounted_pct'] is not None else 'n/a'}%</b>. "
                       f"Customers: {t['customers']} ({t['customers_notified']} notified, {t['customers_accounted']} fully accounted).", st["p"])]
        if r.effectiveness_notes:
            s.append(Paragraph("Effectiveness check: " + escape(r.effectiveness_notes), st["p"]))
        s += [Paragraph("Batches and disposition of stock held", st["h2"]),
              _table([["Batch", "Role", "Status before", "Qty at start", "Qty now", "Disposition", "Note"]] +
                     [[b["batch_number"], b["role"], b["status_before"], f"{b['qty_at_start']:g}", f"{b['current_qty']:g}", b["disposition"], b["disposition_note"]] for b in d["batches"]],
                     widths=[85, 50, 65, 55, 50, 65, 140]),
              Paragraph("Customers", st["h2"]),
              _table([["Customer", "Batch", "Shipped", "Returned", "Destroyed", "Unrecoverable", "Outstanding", "Notified", "Status"]] +
                     [[c["name"], sh["batch_number"], f"{sh['shipped_qty']:g}", f"{sh['returned_qty']:g}", f"{sh['destroyed_qty']:g}", f"{sh['unrecoverable_qty']:g}",
                       f"{sh['outstanding']:g}", f"{c['notify_method'] or '-'} {day(c['notified_at'])}", c["status"]] for c in d["customers"] for sh in c["shipments"]],
                     widths=[85, 60, 42, 42, 45, 55, 50, 70, 55]),
              Paragraph("Regulatory authority", st["h2"]),
              Paragraph(f"Notified on {day(r.authority_notified_on)}; reference {escape(r.authority_reference or '-')}. {escape(r.authority_notes or '')}", st["p"]),
              Paragraph("Timeline", st["h2"]),
              _table([["When", "Who", "Event", "Detail"]] + [[str(e["at"])[:16], e["user"], e["event"], e["detail"]] for e in d["events"]], widths=[80, 90, 90, 255])]
        if sigs:
            s.append(Paragraph("Electronic signatures", st["h2"]))
            s += [Paragraph("&#9998; " + escape(m), st["p"]) for m in sigs]
        s.append(Spacer(1, 8))
        s.append(Paragraph(f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by {COMPANY}. Demonstration software - not a validated system.", st["small"]))
        return s

    return Response(content=_pdf(story, f"Recall report {r.recall_number}"), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="recall-report-{r.recall_number}.pdf"'})
