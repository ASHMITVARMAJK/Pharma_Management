from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import esign
from app.api.deps import audit, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import (
    Capa, Deviation, Inspection, InspectionResult, InventoryTransaction, ManufacturingOrder, Material,
    MaterialBatch, QualityTestParameter, QualityTestTemplate, User,
)
from app.schemas import qp as s

router = APIRouter(prefix="/api/quality", tags=["quality"])
YEAR = lambda: datetime.now().year


# ---------- Test templates ----------
@router.get("/templates", response_model=list[s.TemplateOut])
def list_templates(stage: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("quality:read"))):
    stmt = select(QualityTestTemplate).where(QualityTestTemplate.is_active.is_(True)).order_by(QualityTestTemplate.name)
    if stage:
        stmt = stmt.where(QualityTestTemplate.stage == stage)
    return db.scalars(stmt).all()


@router.post("/templates", response_model=s.TemplateOut)
def create_template(body: s.TemplateIn, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    for p in body.parameters:
        if p.kind == "numeric" and p.min_value is None and p.max_value is None:
            raise HTTPException(400, f"Numeric parameter '{p.name}' needs a min and/or max limit")
        if p.min_value is not None and p.max_value is not None and p.min_value > p.max_value:
            raise HTTPException(400, f"Parameter '{p.name}': min is greater than max")
    if body.material_id and not db.get(Material, body.material_id):
        raise HTTPException(400, "Unknown material")
    t = QualityTestTemplate(name=body.name, stage=body.stage, material_id=body.material_id,
                            parameters=[QualityTestParameter(**p.model_dump()) for p in body.parameters])
    db.add(t)
    commit(db)
    audit(db, u, "create", "quality_template", t.id, new={"name": t.name, "stage": t.stage, "parameters": len(t.parameters)})
    commit(db)
    return t


# ---------- Inspections ----------
def _insp(db, iid) -> Inspection:
    i = db.get(Inspection, iid)
    if not i:
        raise HTTPException(404, "Inspection not found")
    return i


@router.get("/inspections", response_model=list[s.InspectionOut])
def list_inspections(status: str | None = None, stage: str | None = None, batch_id: int | None = None,
                     db: Session = Depends(get_db), _: User = Depends(require("quality:read"))):
    stmt = select(Inspection).order_by(Inspection.id.desc())
    for col, val in ((Inspection.status, status), (Inspection.stage, stage), (Inspection.batch_id, batch_id)):
        if val:
            stmt = stmt.where(col == val)
    return db.scalars(stmt).all()


@router.get("/inspections/pending-batches")
def batches_awaiting_inspection(db: Session = Depends(get_db), _: User = Depends(require("quality:read"))):
    """Quarantined batches that have no open inspection yet."""
    open_ids = set(db.scalars(select(Inspection.batch_id).where(Inspection.status.in_(("pending", "tested")),
                                                                Inspection.batch_id.is_not(None))))
    bs = db.scalars(select(MaterialBatch).where(MaterialBatch.status == "quarantine", MaterialBatch.quantity > 0)
                    .order_by(MaterialBatch.id)).all()
    return [{"id": b.id, "batch_number": b.batch_number, "material": b.material.name, "code": b.material.code,
             "stage": "finished" if b.material.is_finished_product else "incoming", "quantity": b.quantity}
            for b in bs if b.id not in open_ids]


@router.get("/inspections/running-orders")
def running_orders(db: Session = Depends(get_db), _: User = Depends(require("quality:read"))):
    """In-progress manufacturing orders that can take in-process inspections."""
    mos = db.scalars(select(ManufacturingOrder).where(ManufacturingOrder.status == "in_progress")
                     .order_by(ManufacturingOrder.id)).all()
    return [{"id": m.id, "mo_number": m.mo_number, "product": f"{m.product.code} – {m.product.name}",
             "current_stage": next((st.name for st in m.stages if st.status != "done"), None)} for m in mos]


@router.post("/inspections", response_model=s.InspectionOut)
def create_inspection(body: s.InspectionIn, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    t = db.get(QualityTestTemplate, body.template_id)
    if not t or not t.is_active:
        raise HTTPException(400, "Unknown or inactive test template")
    if bool(body.batch_id) == bool(body.mo_id):
        raise HTTPException(400, "Provide exactly one of batch_id or mo_id")
    if body.batch_id:
        b = db.get(MaterialBatch, body.batch_id)
        if not b:
            raise HTTPException(404, "Batch not found")
        if b.status != "quarantine":
            raise HTTPException(409, f"Only quarantined batches can be inspected (batch is {b.status})")
        stage = "finished" if b.material.is_finished_product else "incoming"
        if t.stage != stage:
            raise HTTPException(400, f"Template stage '{t.stage}' does not match batch (needs '{stage}')")
        if t.material_id and t.material_id != b.material_id:
            raise HTTPException(400, "Template is specific to a different material")
        if db.scalar(select(Inspection.id).where(Inspection.batch_id == b.id, Inspection.status.in_(("pending", "tested")))):
            raise HTTPException(409, "This batch already has an open inspection")
    else:
        mo = db.get(ManufacturingOrder, body.mo_id)
        if not mo:
            raise HTTPException(404, "Manufacturing order not found")
        if mo.status != "in_progress":
            raise HTTPException(409, "In-process inspections need an in-progress manufacturing order")
        if t.stage != "in_process":
            raise HTTPException(400, "Template stage must be 'in_process'")
        stage = "in_process"
    i = Inspection(stage=stage, batch_id=body.batch_id, mo_id=body.mo_id, template_id=t.id, inspector_id=u.id)
    db.add(i)
    db.flush()
    i.inspection_number = f"QC-{YEAR()}-{i.id:05d}"
    audit(db, u, "create", "inspection", i.id, new={"number": i.inspection_number, "stage": stage, "batch_id": body.batch_id, "mo_id": body.mo_id})
    commit(db)
    return i


@router.put("/inspections/{iid}/results", response_model=s.InspectionOut)
def record_results(iid: int, body: list[s.ResultIn], db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    i = _insp(db, iid)
    if i.status not in ("pending", "tested"):
        raise HTTPException(409, f"Results are locked: inspection is {i.status}")
    params = {p.id: p for p in i.template.parameters}
    existing = {r.parameter_id: r for r in i.results}
    for r in body:
        p = params.get(r.parameter_id)
        if not p:
            raise HTTPException(400, f"Parameter {r.parameter_id} is not part of this template")
        if p.kind == "numeric":
            if r.value is None:
                raise HTTPException(400, f"'{p.name}' needs a numeric value")
            ok = (p.min_value is None or r.value >= p.min_value) and (p.max_value is None or r.value <= p.max_value)
        else:
            if r.passed is None:
                raise HTTPException(400, f"'{p.name}' needs a pass/fail value")
            ok = r.passed
        old = existing.get(p.id)
        if old:
            audit(db, u, "update", "inspection_result", old.id, old={"value": old.value, "passed": old.passed},
                  new={"value": r.value, "passed": ok})
            old.value, old.passed, old.recorded_by = r.value, ok, u.id
        else:
            new = InspectionResult(inspection_id=i.id, parameter_id=p.id, value=r.value, passed=ok, recorded_by=u.id)
            i.results.append(new)
    db.flush()
    i.status = "tested" if {x.parameter_id for x in i.results} >= set(params) else "pending"
    audit(db, u, "update", "inspection", i.id, new={"status": i.status, "results_recorded": len(i.results)})
    commit(db)
    return i


@router.post("/inspections/{iid}/decision", response_model=s.InspectionOut)
def decide(iid: int, body: s.DecisionIn, db: Session = Depends(get_db), u: User = Depends(require("quality:approve"))):
    i = _insp(db, iid)
    if i.status != "tested":
        raise HTTPException(409, f"Decision needs a fully tested inspection (current status: {i.status})")
    if i.inspector_id == u.id and not u.is_superuser:
        raise HTTPException(403, "Segregation of duties: the inspector cannot approve their own inspection")
    failed = [r.parameter.name for r in i.results if not r.passed]
    if body.decision == "approved" and failed:
        raise HTTPException(400, f"Cannot approve: failed parameters: {', '.join(failed)}. Reject it or raise a deviation.")
    if body.decision == "rejected" and not (body.remarks or "").strip():
        raise HTTPException(400, "Remarks are required when rejecting")
    if esign.required(db, "inspection") or body.password:  # the signer vouches for the recorded results
        esign.sign(db, u, password=body.password, entity_type="inspection", entity_id=i.id, label=i.inspection_number, comment=body.remarks,
                   meaning="Approved for release" if body.decision == "approved" else "Rejected")
    b = i.batch
    if b is not None:
        if b.status != "quarantine":
            raise HTTPException(409, f"Batch is no longer in quarantine ({b.status})")
        if body.decision == "approved" and b.expiry_date and b.expiry_date <= date.today():
            raise HTTPException(400, "Cannot release an expired batch")
        new_status = "released" if body.decision == "approved" else "rejected"
        b.status = new_status
        db.add(InventoryTransaction(batch_id=b.id, material_id=b.material_id, type="status_change", quantity=0,
                                    reason=f"quarantine -> {new_status} (inspection {i.inspection_number})", user_id=u.id))
        audit(db, u, "update", "material_batch", b.id, old={"status": "quarantine"}, new={"status": new_status, "inspection": i.inspection_number})
    i.status, i.decided_by, i.decided_at, i.remarks = body.decision, u.id, datetime.now(timezone.utc), body.remarks
    audit(db, u, body.decision, "inspection", i.id, new={"decision": body.decision, "remarks": body.remarks})
    commit(db)
    return i


# ---------- Deviations & CAPA ----------
@router.get("/deviations", response_model=list[s.DeviationOut])
def list_deviations(status: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("quality:read"))):
    stmt = select(Deviation).order_by(Deviation.id.desc())
    if status:
        stmt = stmt.where(Deviation.status == status)
    return db.scalars(stmt).all()


@router.post("/deviations", response_model=s.DeviationOut)
def raise_deviation(body: s.DeviationIn, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    if body.batch_id and not db.get(MaterialBatch, body.batch_id):
        raise HTTPException(400, "Unknown batch")
    d = Deviation(**body.model_dump(), raised_by=u.id)
    db.add(d)
    db.flush()
    d.number = f"DEV-{YEAR()}-{d.id:05d}"
    audit(db, u, "create", "deviation", d.id, new={"number": d.number, "severity": d.severity, "title": d.title})
    commit(db)
    return d


@router.patch("/deviations/{did}", response_model=s.DeviationOut)
def update_deviation(did: int, body: s.DeviationUpdate, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    d = db.get(Deviation, did)
    if not d:
        raise HTTPException(404, "Deviation not found")
    if d.status == "closed":
        raise HTTPException(409, "Deviation is closed")
    if body.root_cause:
        d.root_cause = body.root_cause
    if body.status == "closed":
        if not (d.root_cause or "").strip():
            raise HTTPException(400, "Record a root cause before closing")
        if any(c.status != "verified" for c in d.capas):
            raise HTTPException(400, "All CAPAs must be verified before closing")
        if d.severity in ("major", "critical") and not d.capas:
            raise HTTPException(400, "Major/critical deviations need at least one CAPA before closing")
        d.closed_at = datetime.now(timezone.utc)
    old = d.status
    d.status = body.status
    audit(db, u, "update", "deviation", d.id, old={"status": old}, new={"status": d.status, "root_cause": d.root_cause})
    commit(db)
    return d


@router.post("/deviations/{did}/capas", response_model=s.CapaOut)
def add_capa(did: int, body: s.CapaIn, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    d = db.get(Deviation, did)
    if not d:
        raise HTTPException(404, "Deviation not found")
    if d.status == "closed":
        raise HTTPException(409, "Deviation is closed")
    c = Capa(deviation_id=did, **body.model_dump())
    db.add(c)
    db.flush()
    c.number = f"CAPA-{YEAR()}-{c.id:05d}"
    audit(db, u, "create", "capa", c.id, new={"number": c.number, "deviation": d.number, "kind": c.kind})
    commit(db)
    return c


def _capa(db, cid) -> Capa:
    c = db.get(Capa, cid)
    if not c:
        raise HTTPException(404, "CAPA not found")
    return c


@router.post("/capas/{cid}/complete", response_model=s.CapaOut)
def complete_capa(cid: int, body: s.CapaComplete, db: Session = Depends(get_db), u: User = Depends(require("quality:write"))):
    c = _capa(db, cid)
    if c.status != "open":
        raise HTTPException(409, f"CAPA is {c.status}")
    c.status, c.completion_notes, c.completed_at = "done", body.completion_notes, datetime.now(timezone.utc)
    audit(db, u, "update", "capa", c.id, old={"status": "open"}, new={"status": "done"})
    commit(db)
    return c


@router.post("/capas/{cid}/verify", response_model=s.CapaOut)
def verify_capa(cid: int, db: Session = Depends(get_db), u: User = Depends(require("quality:approve"))):
    c = _capa(db, cid)
    if c.status != "done":
        raise HTTPException(409, "Only completed CAPAs can be verified")
    if c.completed_at and c.owner_id == u.id and not u.is_superuser:
        raise HTTPException(403, "The CAPA owner cannot verify their own CAPA")
    c.status, c.verified_by = "verified", u.id
    audit(db, u, "update", "capa", c.id, old={"status": "done"}, new={"status": "verified"})
    commit(db)
    return c
