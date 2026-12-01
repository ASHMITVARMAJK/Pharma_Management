"""Configurable approval workflows.

A workflow is an ordered list of steps for one kind of record. Each step says WHO may approve (a permission or a role),
HOW MANY different people must approve, whether the approver must belong to the requester's department, and (purchase
orders only) the order value from which the step applies. Rules that always hold, whatever the configuration:

* nobody approves a record they created (superusers excepted, as before);
* one person cannot approve two steps of the same round - every step needs a different person;
* the steps are copied into the round when it starts, so editing a workflow never changes a round already under way;
* every approval / rejection is stored (append-only) and audited.

With no configuration the defaults reproduce the original fixed rules: one step, the original permission.
The engine never commits - the caller commits together with the record's own status change.
"""
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import esign
from app.api.deps import audit
from app.models import (ApprovalAction, ApprovalRequest, ApprovalWorkflow, Formulation, ManufacturingOrder, ProductionPlan,
                        PurchaseOrder, Recall, Requisition, User)

# entity_type -> what is configurable / how it reads
ENTITY_TYPES = {
    "purchase_order": dict(label="Purchase order", noun="purchase order", amount=True, department=False, can_reject=True,
                           permission="po:approve", step_name="Approval", link="/purchase-orders", awaiting="pending_approval"),
    "requisition": dict(label="Purchase requisition", noun="requisition", amount=False, department=True, can_reject=True,
                        permission="pr:approve", step_name="Department approval", scope="department", link="/requisitions",
                        awaiting="pending_approval"),
    "production_plan": dict(label="Production plan", noun="production plan", amount=False, department=True, can_reject=False,
                            permission="production:approve", step_name="Approval", link="/production", awaiting="draft"),
    "formulation": dict(label="Formulation (BOM)", noun="formulation", amount=False, department=False, can_reject=False,
                        permission="production:approve", step_name="Approval", link="/production", awaiting="draft"),
    "recall": dict(label="Product recall", noun="recall", amount=False, department=False, can_reject=True, permission="recall:approve",
                   step_name="Recall approval", link="/recalls", awaiting="pending_approval"),
    "manufacturing_order": dict(label="Manufacturing order authorization", noun="manufacturing order", amount=False,
                                department=False, can_reject=False, permission="production:approve",
                                step_name="Authorization", link="/production", awaiting="planned"),
}
MAX_STEPS, MAX_APPROVALS = 6, 5


def default_steps(entity_type: str) -> list[dict]:
    m = ENTITY_TYPES[entity_type]
    return [{"seq": 1, "name": m["step_name"], "permission": m["permission"], "role_id": None, "role_name": None,
             "min_approvals": 1, "scope": m.get("scope", "any"), "min_amount": None, "signature": False}]


def configured_steps(db: Session, entity_type: str) -> list[dict]:
    row = db.scalar(select(ApprovalWorkflow).where(ApprovalWorkflow.entity_type == entity_type))
    return list(row.steps) if row and row.steps else default_steps(entity_type)


def steps_for(db: Session, entity_type: str, amount: float | None) -> list[dict]:
    """The steps that apply to a record of this value (amount thresholds), renumbered 1..n."""
    out = [dict(s) for s in configured_steps(db, entity_type) if not s.get("min_amount") or (amount or 0) >= s["min_amount"]]
    for i, s in enumerate(out, 1):
        s["seq"] = i
    return out


# ------------------------------------------------------------------ entity adapters
def _info(db: Session, entity_type: str, e) -> dict:
    """Common facts about a record being approved."""
    if entity_type == "purchase_order":
        return dict(id=e.id, number=e.po_number, summary=e.supplier.name, creator_id=e.created_by, department_id=None,
                    amount=round(sum(i.quantity * i.unit_price for i in e.items), 2), status=e.status)
    if entity_type == "requisition":
        return dict(id=e.id, number=e.pr_number, summary=f"{len(e.items)} item(s)" + (f" · {e.priority}" if e.priority == "urgent" else ""),
                    creator_id=e.requested_by, department_id=e.department_id, amount=None, status=e.status)
    if entity_type == "production_plan":
        return dict(id=e.id, number=e.plan_number, summary=f"{e.product.code} × {e.planned_qty:g}", creator_id=e.created_by,
                    department_id=e.department_id, amount=None, status=e.status)
    if entity_type == "formulation":
        return dict(id=e.id, number=f"{e.product.code} v{e.version}", summary=f"batch size {e.batch_size:g}", creator_id=e.created_by,
                    department_id=None, amount=None, status=e.status)
    if entity_type == "recall":
        return dict(id=e.id, number=e.recall_number, summary=f"Class {e.classification} - {e.title}", creator_id=e.created_by,
                    department_id=None, amount=None, status=e.status)
    return dict(id=e.id, number=e.mo_number, summary=f"{e.product.code} × {e.planned_qty:g}", creator_id=e.created_by,
                department_id=None, amount=None, status=e.status)


MODELS = {"purchase_order": PurchaseOrder, "requisition": Requisition, "production_plan": ProductionPlan,
          "formulation": Formulation, "manufacturing_order": ManufacturingOrder, "recall": Recall}


def entity_info(db: Session, entity_type: str, entity_id: int) -> dict | None:
    e = db.get(MODELS[entity_type], entity_id)
    return _info(db, entity_type, e) if e else None


# ------------------------------------------------------------------ rounds and checks
def open_request(db: Session, entity_type: str, entity_id: int) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.entity_type == entity_type, ApprovalRequest.entity_id == entity_id,
                                                   ApprovalRequest.status == "pending"))


def latest_request(db: Session, entity_type: str, entity_id: int) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.entity_type == entity_type, ApprovalRequest.entity_id == entity_id)
                     .order_by(ApprovalRequest.id.desc()).limit(1))


def _approvers(req: ApprovalRequest, seq: int) -> list[int]:
    return list(dict.fromkeys(a.user_id for a in req.actions if a.step_seq == seq and a.action == "approve"))


def current_step(req_steps: list[dict], actions) -> dict | None:
    for s in req_steps:
        if len({a.user_id for a in actions if a.step_seq == s["seq"] and a.action == "approve"}) < s["min_approvals"]:
            return s
    return None


def authority_text(step: dict) -> str:
    return f"role '{step['role_name']}'" if step.get("role_id") else f"holders of the permission '{step.get('permission')}'"


def qualifies(user: User, step: dict) -> bool:
    if user.is_superuser:
        return True
    if step.get("role_id") and step["role_id"] in {r.id for r in user.roles}:
        return True
    return bool(step.get("permission")) and step["permission"] in user.permission_codes


def why_not(user: User, step: dict, info: dict, actions, action: str, entity_type: str) -> tuple[int, str] | None:
    """None if `user` may act on `step`; otherwise (http status, message)."""
    noun = ENTITY_TYPES[entity_type]["noun"]
    if info["creator_id"] == user.id and not user.is_superuser:
        return 403, f"Segregation of duties: you cannot approve/reject your own {noun}"
    if not qualifies(user, step):
        return 403, f"Step '{step['name']}' can only be decided by {authority_text(step)}"
    if step.get("scope") == "department" and not (user.is_superuser or "dept:all" in user.permission_codes) \
            and info["department_id"] != user.department_id:
        return 403, (f"Department rule: only a member of the requesting department (or a user with "
                     f"cross-department access) can decide this {noun}")
    if action == "approve" and any(a.user_id == user.id and a.action == "approve" for a in actions):
        return 403, "You already approved an earlier step; each step of an approval needs a different person"
    return None


@dataclass
class Outcome:
    completed: bool   # every step is now approved -> the caller performs the record's final transition
    rejected: bool    # the round was rejected -> the caller performs the rejection
    request: ApprovalRequest
    step: dict        # the step this decision was recorded against


def decide(db: Session, user: User, entity_type: str, entity_id: int, *, action: str = "approve", comment: str | None = None,
           require_comment: bool = False, password: str | None = None) -> Outcome:
    """Record `user`'s approval or rejection of the record's current step. Raises 403/409/400 if not allowed."""
    meta = ENTITY_TYPES[entity_type]
    info = entity_info(db, entity_type, entity_id)
    if not info:
        raise HTTPException(404, f"{meta['label']} not found")
    if action == "reject" and not meta["can_reject"]:
        raise HTTPException(400, f"A {meta['noun']} cannot be rejected")
    if require_comment and action == "reject" and not (comment or "").strip():
        raise HTTPException(400, "A comment is required when rejecting")
    req = open_request(db, entity_type, entity_id)
    steps = req.steps if req else steps_for(db, entity_type, info["amount"])
    if not steps:
        raise HTTPException(409, "No approval step applies to this record - check the approval workflow settings")
    step = current_step(steps, req.actions if req else [])
    if step is None:  # cannot normally happen: a fully approved round is closed
        raise HTTPException(409, "This record has already been fully approved")
    problem = why_not(user, step, info, req.actions if req else [], action, entity_type)
    if problem:
        raise HTTPException(*problem)
    signing = bool(step.get("signature") or password)
    if signing:  # verify the password BEFORE writing anything, so a refused attempt leaves no trace except its own log entry
        esign.check_password(user, password, entity_type, entity_id)
    if not req:
        req = ApprovalRequest(entity_type=entity_type, entity_id=entity_id, steps=steps, status="pending",
                              started_by=info["creator_id"], amount=info["amount"])
        db.add(req)
        db.flush()
    sig = None
    if signing:  # this step is signed: password re-entry binds the person to the record's content
        sig = esign.sign(db, user, password=password, entity_type=entity_type, entity_id=entity_id, label=info["number"], comment=comment,
                         meaning=f"{'Approved' if action == 'approve' else 'Rejected'} - {step['name']}", verified=True)
    req.actions.append(ApprovalAction(step_seq=step["seq"], step_name=step["name"], user_id=user.id, action=action,
                                      comment=(comment or "").strip()[:300] or None, signature_id=sig.id if sig else None))
    if action == "reject":
        req.status, req.completed_at = "rejected", datetime.now(timezone.utc)
        return Outcome(False, True, req, step)
    if current_step(req.steps, req.actions) is None:
        req.status, req.completed_at = "approved", datetime.now(timezone.utc)
        return Outcome(True, False, req, step)
    done = len(_approvers(req, step["seq"]))
    audit(db, user, "approve_step", entity_type, entity_id,
          new={"step": step["name"], "step_no": step["seq"], "of": len(req.steps), "approvals_at_step": done,
               "required_at_step": step["min_approvals"]})
    return Outcome(False, False, req, step)


def cancel_open(db: Session, entity_type: str, entity_id: int) -> None:
    req = open_request(db, entity_type, entity_id)
    if req:
        req.status, req.completed_at = "cancelled", datetime.now(timezone.utc)


# ------------------------------------------------------------------ read side: progress and inbox
def _names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def _progress_one(db: Session, user: User, entity_type: str, info: dict, req: ApprovalRequest | None, names: dict) -> dict:
    awaiting = info["status"] == ENTITY_TYPES[entity_type]["awaiting"]
    steps = req.steps if req else steps_for(db, entity_type, info["amount"])
    actions = req.actions if req else []
    cur = current_step(steps, actions) if (not req or req.status == "pending") else None
    rows = []
    for s in steps:
        appr = [a for a in actions if a.step_seq == s["seq"] and a.action == "approve"]
        rej = [a for a in actions if a.step_seq == s["seq"] and a.action == "reject"]
        state = "rejected" if rej else "done" if len({a.user_id for a in appr}) >= s["min_approvals"] else \
            "current" if cur and cur["seq"] == s["seq"] else "waiting"
        rows.append({"seq": s["seq"], "name": s["name"], "authority": authority_text(s), "min_approvals": s["min_approvals"],
                     "scope": s.get("scope", "any"), "signature": bool(s.get("signature")), "state": state,
                     "approvals": [{"user_id": a.user_id, "user": names.get(a.user_id, f"user #{a.user_id}"), "at": a.created_at,
                                    "comment": a.comment} for a in appr]})
    can_act, reason = False, None
    if awaiting and cur and (not req or req.status == "pending"):
        problem = why_not(user, cur, info, actions, "approve", entity_type)
        can_act, reason = problem is None, problem[1] if problem else None
    return {"id": info["id"], "status": req.status if req else "not_started", "awaiting": awaiting,
            "current_step": cur["seq"] if cur else None, "total_steps": len(steps), "steps": rows,
            "requires_signature": bool(cur and cur.get("signature")),
            "can_act": can_act, "why_not": reason}


def progress(db: Session, user: User, entity_type: str, ids: list[int]) -> dict[int, dict]:
    out = {}
    for i in ids:
        info = entity_info(db, entity_type, i)
        if not info:
            continue
        req = open_request(db, entity_type, i) or latest_request(db, entity_type, i)
        names = _names(db, [a.user_id for a in req.actions] if req else [])
        out[i] = _progress_one(db, user, entity_type, info, req, names)
    return out


def inbox(db: Session, user: User) -> list[dict]:
    """Everything waiting for THIS person to approve its current step."""
    items = []
    for t, meta in ENTITY_TYPES.items():
        for e in db.scalars(select(MODELS[t]).where(MODELS[t].status == meta["awaiting"]).order_by(MODELS[t].id)):
            info = _info(db, t, e)
            req = open_request(db, t, e.id)
            steps = req.steps if req else steps_for(db, t, info["amount"])
            actions = req.actions if req else []
            cur = current_step(steps, actions)
            if not cur or why_not(user, cur, info, actions, "approve", t):
                continue
            names = _names(db, [a.user_id for a in actions])
            items.append({"type": t, "type_label": meta["label"], "id": e.id, "number": info["number"], "summary": info["summary"],
                          "amount": info["amount"], "link": meta["link"], "can_reject": meta["can_reject"],
                          "requires_signature": bool(cur.get("signature")),
                          "step": cur["name"], "step_no": cur["seq"], "of": len(steps),
                          "approvals_at_step": len({a.user_id for a in actions if a.step_seq == cur["seq"] and a.action == "approve"}),
                          "required_at_step": cur["min_approvals"],
                          "approved_so_far": [f"{names.get(a.user_id, '?')} ({a.step_name})" for a in actions if a.action == "approve"]})
    return items
