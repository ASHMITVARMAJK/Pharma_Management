"""Purchase requisitions and production plans.

Department rules: a user sees requisitions / plans of their own department (or ones they created). Holders of the
`dept:all` permission (and superusers) see every department. Approving a requisition needs `pr:approve` AND membership of
the requesting department (or `dept:all`) - the department head approves, then Procurement converts it into a PO."""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import approvals
from app.esign import SignIn
from app.api.deps import audit, current_user, require
from app.api.production_routes import new_order
from app.api.routes import commit
from app.db.session import get_db
from app.models import (Formulation, Material, ProductionPlan, PurchaseOrder, PurchaseOrderItem, Requisition,
                        RequisitionItem, Supplier, User)

router = APIRouter(prefix="/api", tags=["planning"])


def dept_all(u: User) -> bool:
    return u.is_superuser or "dept:all" in u.permission_codes


def in_scope(u: User, dept_id, owner_id) -> bool:
    """Own department, own record, or full cross-department visibility."""
    return dept_all(u) or owner_id == u.id or (dept_id is not None and dept_id == u.department_id)


def _name(db, uid):
    x = db.get(User, uid) if uid else None
    return x.full_name if x else None


# =============================== Purchase requisitions ===============================
class ReqItemIn(BaseModel):
    material_id: int
    quantity: float = Field(gt=0)


class ReqIn(BaseModel):
    priority: str = Field(default="normal", pattern="^(normal|urgent)$")
    needed_by: date | None = None
    justification: str | None = Field(default=None, max_length=500)
    items: list[ReqItemIn] = Field(min_length=1)


class DecisionIn(BaseModel):
    comment: str | None = Field(default=None, max_length=300)
    password: str | None = Field(default=None, max_length=200)  # electronic signature, when the step requires one


class ConvertIn(BaseModel):
    supplier_id: int
    expected_date: date | None = None
    notes: str | None = None
    prices: dict[int, float] = {}  # material_id -> unit price (optional)


def _req_out(db, r: Requisition):
    po = db.get(PurchaseOrder, r.po_id) if r.po_id else None
    return {"id": r.id, "pr_number": r.pr_number, "status": r.status, "priority": r.priority, "needed_by": r.needed_by,
            "justification": r.justification, "department": r.department.name if r.department else None,
            "department_id": r.department_id, "requested_by": r.requested_by, "requested_by_name": _name(db, r.requested_by),
            "decided_by_name": _name(db, r.decided_by), "decided_at": r.decided_at, "decision_comment": r.decision_comment,
            "po_id": r.po_id, "po_number": po.po_number if po else None, "created_at": r.created_at,
            "items": [{"id": i.id, "material_id": i.material_id, "code": i.material.code, "name": i.material.name,
                       "unit": i.material.unit, "quantity": i.quantity} for i in r.items]}


def _get_req(db, rid, u) -> Requisition:
    r = db.get(Requisition, rid)
    visible = r and (in_scope(u, r.department_id, r.requested_by)
                     or ("po:write" in u.permission_codes and r.status in ("approved", "converted")))
    if not visible:
        raise HTTPException(404, "Requisition not found")
    return r


def _req_move(db, r, u, allowed, to, action, **extra):
    if r.status not in allowed:
        raise HTTPException(409, f"Cannot {action} a requisition in status '{r.status}'")
    old = r.status
    r.status = to
    for k, v in extra.items():
        setattr(r, k, v)
    audit(db, u, action, "requisition", r.id, old={"status": old}, new={"status": to, "pr_number": r.pr_number})


@router.get("/requisitions")
def list_requisitions(status: str | None = None, department_id: int | None = None, db: Session = Depends(get_db),
                      u: User = Depends(require("pr:read"))):
    stmt = select(Requisition).order_by(Requisition.id.desc())
    if status:
        stmt = stmt.where(Requisition.status == status)
    if department_id:
        stmt = stmt.where(Requisition.department_id == department_id)
    procurement = "po:write" in u.permission_codes
    return [_req_out(db, r) for r in db.scalars(stmt)
            if in_scope(u, r.department_id, r.requested_by) or (procurement and r.status in ("approved", "converted"))]


@router.get("/requisitions/{rid}")
def get_requisition(rid: int, db: Session = Depends(get_db), u: User = Depends(require("pr:read"))):
    return _req_out(db, _get_req(db, rid, u))


@router.post("/requisitions")
def create_requisition(body: ReqIn, db: Session = Depends(get_db), u: User = Depends(require("pr:write"))):
    seen = set()
    for it in body.items:
        m = db.get(Material, it.material_id)
        if not m or not m.is_active or m.is_finished_product:
            raise HTTPException(400, f"Material id {it.material_id} must be an active raw material / packaging item")
        if it.material_id in seen:
            raise HTTPException(400, f"Duplicate material {m.code}: combine the quantities into one line")
        seen.add(it.material_id)
    r = Requisition(department_id=u.department_id, requested_by=u.id, priority=body.priority, needed_by=body.needed_by,
                    justification=body.justification, items=[RequisitionItem(**i.model_dump()) for i in body.items])
    db.add(r)
    db.flush()
    r.pr_number = f"PR-{datetime.now().year}-{r.id:05d}"
    audit(db, u, "create", "requisition", r.id, new={"pr_number": r.pr_number, "department_id": r.department_id,
                                                      "items": len(body.items), "priority": r.priority})
    commit(db)
    return _req_out(db, r)


@router.post("/requisitions/{rid}/submit")
def submit_requisition(rid: int, db: Session = Depends(get_db), u: User = Depends(require("pr:write"))):
    r = _get_req(db, rid, u)
    if r.requested_by != u.id and not dept_all(u):
        raise HTTPException(403, "Only the requester can submit this requisition")
    _req_move(db, r, u, {"draft"}, "pending_approval", "submit")
    commit(db)
    return _req_out(db, r)


def _decide_req(db, rid, u, to, action, comment, password=None):
    r = _get_req(db, rid, u)
    if r.status != "pending_approval":
        raise HTTPException(409, f"Cannot {action} a requisition in status '{r.status}'")
    # who may decide (permission / role, same department, different person per step) comes from the approval workflow
    out = approvals.decide(db, u, "requisition", r.id, action=action, comment=comment, require_comment=True, password=password)
    if out.rejected or out.completed:
        _req_move(db, r, u, {"pending_approval"}, to, action, decided_by=u.id,
                  decided_at=datetime.now(timezone.utc), decision_comment=comment)
    commit(db)
    return _req_out(db, r)


@router.post("/requisitions/{rid}/approve")
def approve_requisition(rid: int, body: DecisionIn | None = None, db: Session = Depends(get_db),
                        u: User = Depends(current_user)):
    return _decide_req(db, rid, u, "approved", "approve", body.comment if body else None, body.password if body else None)


@router.post("/requisitions/{rid}/reject")
def reject_requisition(rid: int, body: DecisionIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _decide_req(db, rid, u, "rejected", "reject", body.comment, body.password)


@router.post("/requisitions/{rid}/cancel")
def cancel_requisition(rid: int, db: Session = Depends(get_db), u: User = Depends(require("pr:read"))):
    r = _get_req(db, rid, u)
    if r.requested_by != u.id and not ("pr:approve" in u.permission_codes and in_scope(u, r.department_id, None)) \
            and not u.is_superuser:
        raise HTTPException(403, "Only the requester or an approver of the department can cancel")
    _req_move(db, r, u, {"draft", "pending_approval", "approved"}, "cancelled", "cancel")
    approvals.cancel_open(db, "requisition", r.id)
    commit(db)
    return _req_out(db, r)


@router.post("/requisitions/{rid}/convert")
def convert_requisition(rid: int, body: ConvertIn, db: Session = Depends(get_db), u: User = Depends(require("po:write"))):
    """Procurement turns an approved requisition into a draft purchase order."""
    r = _get_req(db, rid, u)
    if r.status != "approved":
        raise HTTPException(409, f"Only approved requisitions can be converted (current: {r.status})")
    sup = db.get(Supplier, body.supplier_id)
    if not sup or not sup.is_active:
        raise HTTPException(400, "Unknown or inactive supplier")
    po = PurchaseOrder(supplier_id=sup.id, expected_date=body.expected_date, created_by=u.id,
                       notes=body.notes or f"From requisition {r.pr_number}",
                       items=[PurchaseOrderItem(material_id=i.material_id, quantity=i.quantity,
                                                unit_price=body.prices.get(i.material_id, 0)) for i in r.items])
    db.add(po)
    db.flush()
    po.po_number = f"PO-{datetime.now().year}-{po.id:05d}"
    audit(db, u, "create", "purchase_order", po.id, new={"po_number": po.po_number, "supplier_id": sup.id,
                                                          "from_requisition": r.pr_number})
    _req_move(db, r, u, {"approved"}, "converted", "convert", po_id=po.id)
    commit(db)
    return _req_out(db, r)


# =============================== Production plans ===============================
class PlanIn(BaseModel):
    product_id: int
    planned_qty: float = Field(gt=0)
    planned_start: date
    planned_end: date
    notes: str | None = Field(default=None, max_length=500)


def _plan_out(db, p: ProductionPlan, others: list[ProductionPlan]):
    today = date.today()
    mo = p.order
    active = p.status in ("draft", "approved", "ordered")
    delayed = False
    if p.status in ("draft", "approved") and p.planned_start < today:
        delayed = True  # should have started but no manufacturing order exists
    elif mo and mo.status not in ("completed", "cancelled") and p.planned_end < today:
        delayed = True
    overlap = [o.plan_number for o in others if o.id != p.id and o.status in ("approved", "ordered")
               and o.planned_start <= p.planned_end and p.planned_start <= o.planned_end] if active else []
    return {"id": p.id, "plan_number": p.plan_number, "status": p.status, "product_id": p.product_id,
            "product_code": p.product.code, "product_name": p.product.name, "unit": p.product.unit,
            "planned_qty": p.planned_qty, "planned_start": p.planned_start, "planned_end": p.planned_end,
            "notes": p.notes, "department": p.department.name if p.department else None, "created_by": p.created_by,
            "created_by_name": _name(db, p.created_by), "approved_by_name": _name(db, p.approved_by),
            "mo_id": p.mo_id, "mo_number": mo.mo_number if mo else None, "mo_status": mo.status if mo else None,
            "quantity_produced": mo.quantity_produced if mo else None, "delayed": delayed,
            "overlaps_with": overlap, "created_at": p.created_at}


def _get_plan(db, pid, u) -> ProductionPlan:
    p = db.get(ProductionPlan, pid)
    if not p or not in_scope(u, p.department_id, p.created_by):
        raise HTTPException(404, "Production plan not found")
    return p


@router.get("/production/plans")
def list_plans(status: str | None = None, department_id: int | None = None, db: Session = Depends(get_db),
               u: User = Depends(require("production:read"))):
    allp = db.scalars(select(ProductionPlan).order_by(ProductionPlan.planned_start.desc(), ProductionPlan.id.desc())).all()
    visible = [p for p in allp if in_scope(u, p.department_id, p.created_by) and (not status or p.status == status)
               and (not department_id or p.department_id == department_id)]
    return [_plan_out(db, p, allp) for p in visible]


@router.post("/production/plans")
def create_plan(body: PlanIn, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    prod = db.get(Material, body.product_id)
    if not prod or not prod.is_finished_product or not prod.is_active:
        raise HTTPException(400, "Product must be an active finished product")
    if body.planned_end < body.planned_start:
        raise HTTPException(400, "Planned end is before planned start")
    if not db.scalar(select(Formulation.id).where(Formulation.product_id == prod.id, Formulation.status == "approved")):
        raise HTTPException(400, f"{prod.code} has no approved formulation yet - approve one before planning production")
    p = ProductionPlan(product_id=prod.id, planned_qty=body.planned_qty, planned_start=body.planned_start,
                       planned_end=body.planned_end, notes=body.notes, created_by=u.id, department_id=u.department_id)
    db.add(p)
    db.flush()
    p.plan_number = f"PLAN-{datetime.now().year}-{p.id:04d}"
    audit(db, u, "create", "production_plan", p.id, new={"plan_number": p.plan_number, "product": prod.code,
                                                          "qty": body.planned_qty, "start": str(body.planned_start),
                                                          "end": str(body.planned_end)})
    commit(db)
    return _plan_out(db, p, [])


def _plan_move(db, p, u, allowed, to, action, **extra):
    if p.status not in allowed:
        raise HTTPException(409, f"Cannot {action} a plan in status '{p.status}'")
    old = p.status
    p.status = to
    for k, v in extra.items():
        setattr(p, k, v)
    audit(db, u, action, "production_plan", p.id, old={"status": old}, new={"status": to, "plan_number": p.plan_number})


@router.post("/production/plans/{pid}/approve")
def approve_plan(pid: int, body: SignIn | None = None, db: Session = Depends(get_db), u: User = Depends(current_user)):
    p = _get_plan(db, pid, u)
    if p.status != "draft":
        raise HTTPException(409, f"Cannot approve a plan in status '{p.status}'")
    out = approvals.decide(db, u, "production_plan", p.id, password=body.password if body else None, comment=body.comment if body else None)
    if out.completed:  # with a multi-step workflow the plan stays a draft until every step is approved
        _plan_move(db, p, u, {"draft"}, "approved", "approve", approved_by=u.id)
    commit(db)
    return _plan_out(db, p, db.scalars(select(ProductionPlan)).all())


@router.post("/production/plans/{pid}/create-order")
def plan_to_order(pid: int, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    """Turn an approved plan into a (planned) manufacturing order using the product's approved formulation."""
    p = _get_plan(db, pid, u)
    if p.status != "approved":
        raise HTTPException(409, f"Only approved plans can be turned into an order (current: {p.status})")
    f = db.scalar(select(Formulation).where(Formulation.product_id == p.product_id, Formulation.status == "approved"))
    if not f:
        raise HTTPException(409, "The product no longer has an approved formulation")
    mo = new_order(db, u, f.id, p.planned_qty, p.planned_start, f"From {p.plan_number}")
    _plan_move(db, p, u, {"approved"}, "ordered", "create_order", mo_id=mo.id, order=mo)
    commit(db)
    return _plan_out(db, p, db.scalars(select(ProductionPlan)).all())


@router.post("/production/plans/{pid}/cancel")
def cancel_plan(pid: int, db: Session = Depends(get_db), u: User = Depends(require("production:write"))):
    p = _get_plan(db, pid, u)
    _plan_move(db, p, u, {"draft", "approved"}, "cancelled", "cancel")
    approvals.cancel_open(db, "production_plan", p.id)
    commit(db)
    return _plan_out(db, p, db.scalars(select(ProductionPlan)).all())
