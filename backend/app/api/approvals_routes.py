"""Approval inbox / progress / history and the admin editor for approval workflows."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import approvals as ap
from app import esign
from app.api.deps import audit, current_user, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import ApprovalRequest, ApprovalWorkflow, ElectronicSignature, Permission, Role, User

router = APIRouter(prefix="/api", tags=["approvals"])


def _type(t: str) -> dict:
    if t not in ap.ENTITY_TYPES:
        raise HTTPException(404, "Unknown approval type")
    return ap.ENTITY_TYPES[t]


# ---------------------------------------------------------------- inbox / progress / history
@router.get("/approvals/inbox")
def inbox(db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Records whose CURRENT approval step this person may decide right now."""
    return ap.inbox(db, u)


@router.get("/approvals/progress")
def progress(type: str, ids: str = Query(min_length=1, max_length=2000), db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Step-by-step approval state for several records of one type (used to show progress in lists)."""
    _type(type)
    try:
        wanted = list(dict.fromkeys(int(x) for x in ids.split(",") if x.strip()))[:200]
    except ValueError:
        raise HTTPException(400, "ids must be comma-separated numbers")
    return ap.progress(db, u, type, wanted)


@router.get("/approvals/history/{type}/{entity_id}")
def history(type: str, entity_id: int, db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Every approval round of a record with each person's decision (who, when, comment)."""
    _type(type)
    reqs = list(db.scalars(select(ApprovalRequest).where(ApprovalRequest.entity_type == type, ApprovalRequest.entity_id == entity_id)
                           .order_by(ApprovalRequest.id)))
    names = ap._names(db, [a.user_id for r in reqs for a in r.actions])
    sigs = {s.id: esign.manifest(s) for s in db.scalars(select(ElectronicSignature).where(
        ElectronicSignature.id.in_([a.signature_id for r in reqs for a in r.actions if a.signature_id] or [0])))}
    return [{"id": r.id, "status": r.status, "amount": r.amount, "started": r.created_at, "completed": r.completed_at,
             "steps": r.steps,
             "actions": [{"step": a.step_name, "step_no": a.step_seq, "action": a.action, "user_id": a.user_id,
                          "user": names.get(a.user_id), "comment": a.comment, "at": a.created_at,
                          "signature_id": a.signature_id, "signature": sigs.get(a.signature_id)} for a in r.actions]} for r in reqs]


# ---------------------------------------------------------------- workflow editor
class StepIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    permission: str | None = None
    role_id: int | None = None
    min_approvals: int = Field(default=1, ge=1, le=ap.MAX_APPROVALS)
    scope: Literal["any", "department"] = "any"
    min_amount: float | None = Field(default=None, ge=0)
    signature: bool = False  # the approver must re-enter their password (electronic signature) at this step


class WorkflowIn(BaseModel):
    steps: list[StepIn] = Field(min_length=1, max_length=ap.MAX_STEPS)


def _validated_steps(db: Session, entity_type: str, body: WorkflowIn) -> list[dict]:
    meta = ap.ENTITY_TYPES[entity_type]
    perms = set(db.scalars(select(Permission.code)))
    roles = {r.id: r.name for r in db.scalars(select(Role))}
    out = []
    for i, s in enumerate(body.steps, 1):
        if bool(s.permission) == bool(s.role_id):
            raise HTTPException(400, f"Step {i} ('{s.name}'): choose exactly one approver - a permission or a role")
        if s.permission and s.permission not in perms:
            raise HTTPException(400, f"Step {i}: unknown permission '{s.permission}'")
        if s.role_id and s.role_id not in roles:
            raise HTTPException(400, f"Step {i}: unknown role")
        if s.scope == "department" and not meta["department"]:
            raise HTTPException(400, f"Step {i}: a {meta['noun']} is not tied to a department, so 'same department' cannot be required")
        if s.min_amount and not meta["amount"]:
            raise HTTPException(400, f"Step {i}: a {meta['noun']} has no value, so a minimum amount cannot be used")
        out.append({"seq": i, "name": s.name.strip(), "permission": s.permission, "role_id": s.role_id,
                    "role_name": roles.get(s.role_id), "min_approvals": s.min_approvals, "scope": s.scope,
                    "min_amount": s.min_amount or None, "signature": s.signature})
    if not any(not s["min_amount"] for s in out):
        raise HTTPException(400, "At least one step must apply to every record (leave its minimum amount empty), "
                                 "otherwise small records would need no approval at all")
    return out


def _out(db: Session, entity_type: str) -> dict:
    meta = ap.ENTITY_TYPES[entity_type]
    row = db.scalar(select(ApprovalWorkflow).where(ApprovalWorkflow.entity_type == entity_type))
    steps = list(row.steps) if row and row.steps else ap.default_steps(entity_type)
    by = db.get(User, row.updated_by) if row and row.updated_by else None
    return {"entity_type": entity_type, "label": meta["label"], "has_amount": meta["amount"], "has_department": meta["department"],
            "can_reject": meta["can_reject"], "steps": steps, "is_default": steps == ap.default_steps(entity_type),
            "updated_at": row.updated_at if row else None, "updated_by": by.full_name if by else None,
            "in_flight": len(list(db.scalars(select(ApprovalRequest.id).where(ApprovalRequest.entity_type == entity_type,
                                                                              ApprovalRequest.status == "pending"))))}


@router.get("/workflows")
def list_workflows(db: Session = Depends(get_db), _: User = Depends(require("workflow:read"))):
    return {"workflows": [_out(db, t) for t in ap.ENTITY_TYPES],
            "permissions": sorted(db.scalars(select(Permission.code))),
            "roles": [{"id": r.id, "name": r.name} for r in db.scalars(select(Role).order_by(Role.name))],
            "limits": {"max_steps": ap.MAX_STEPS, "max_approvals": ap.MAX_APPROVALS}}


@router.put("/workflows/{entity_type}")
def put_workflow(entity_type: str, body: WorkflowIn, db: Session = Depends(get_db), u: User = Depends(require("workflow:write"))):
    _type(entity_type)
    steps = _validated_steps(db, entity_type, body)
    old = ap.configured_steps(db, entity_type)
    row = db.scalar(select(ApprovalWorkflow).where(ApprovalWorkflow.entity_type == entity_type))
    if row:
        row.steps, row.updated_by = steps, u.id
        row.updated_at = ap.datetime.now(ap.timezone.utc)
    else:
        db.add(ApprovalWorkflow(entity_type=entity_type, steps=steps, updated_by=u.id))
    audit(db, u, "update", "approval_workflow", entity_type, old={"steps": old}, new={"steps": steps})
    commit(db)
    return _out(db, entity_type)


@router.post("/workflows/{entity_type}/reset")
def reset_workflow(entity_type: str, db: Session = Depends(get_db), u: User = Depends(require("workflow:write"))):
    _type(entity_type)
    old = ap.configured_steps(db, entity_type)
    row = db.scalar(select(ApprovalWorkflow).where(ApprovalWorkflow.entity_type == entity_type))
    new = ap.default_steps(entity_type)
    if row:
        row.steps, row.updated_by = new, u.id
        row.updated_at = ap.datetime.now(ap.timezone.utc)
    else:
        db.add(ApprovalWorkflow(entity_type=entity_type, steps=new, updated_by=u.id))
    audit(db, u, "update", "approval_workflow", entity_type, old={"steps": old}, new={"steps": new, "reset_to_default": True})
    commit(db)
    return _out(db, entity_type)
