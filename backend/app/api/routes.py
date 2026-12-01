from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import ADMIN_ROLES, assert_can_grant, audit, current_user, require, snapshot
from app.core import guard
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models import (AuditLog, Department, Deviation, DispatchOrder, Inspection, ManufacturingOrder, Material, MaterialBatch,
                        MaterialCategory, Role, Supplier, User)
from app.schemas import schemas as s

router = APIRouter(prefix="/api")


def commit(db: Session):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Duplicate or invalid reference (unique code/email already exists?)")


# ---------- Auth ----------
@router.post("/auth/login", response_model=s.Token, tags=["auth"])
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    guard.check_lock(form.username)
    user = db.scalar(select(User).where(User.email == form.username))
    if not user or not user.is_active or not verify_password(form.password, user.hashed_password):
        guard.register_failure(form.username)
        raise HTTPException(401, "Incorrect email or password")
    guard.register_success(form.username)
    user.last_login = datetime.now(timezone.utc)
    audit(db, user, "login", "user", user.id)
    commit(db)
    return s.Token(access_token=create_access_token(str(user.id)))


@router.get("/auth/me", response_model=s.Me, tags=["auth"])
def me(user: User = Depends(current_user)):
    data = s.UserOut.model_validate(user).model_dump()
    perms = sorted(user.permission_codes) if not user.is_superuser else ["*"]
    return s.Me(**data, permissions=perms)


# ---------- Departments ----------
@router.get("/departments", response_model=list[s.DepartmentOut], tags=["departments"])
def list_departments(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.scalars(select(Department).order_by(Department.name)).all()


@router.post("/departments", response_model=s.DepartmentOut, tags=["departments"])
def create_department(body: s.DepartmentIn, db: Session = Depends(get_db), u: User = Depends(require("user:write"))):
    d = Department(**body.model_dump())
    db.add(d)
    commit(db)
    audit(db, u, "create", "department", d.id, new=body.model_dump())
    commit(db)
    return d


# ---------- Roles ----------
@router.get("/roles", response_model=list[s.RoleOut], tags=["roles"])
def list_roles(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.scalars(select(Role).order_by(Role.name)).all()


# ---------- Users / employees ----------
def _roles_for(db: Session, actor: User, role_ids: list[int]) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids)))) if role_ids else []
    if len(roles) != len(set(role_ids)):
        raise HTTPException(400, "Unknown role")
    if any(r.name in ADMIN_ROLES for r in roles) and not actor.is_superuser:
        raise HTTPException(403, "Only a super administrator can assign administrator roles")
    assert_can_grant(actor, {p.code for r in roles for p in r.permissions})
    return roles


def _user_out(u: User) -> s.UserOut:
    out = s.UserOut.model_validate(u)
    out.locked = guard.is_locked(u.email)
    return out


@router.get("/users", response_model=list[s.UserOut], tags=["users"])
def list_users(department_id: int | None = None, db: Session = Depends(get_db), _: User = Depends(require("user:read"))):
    stmt = select(User).order_by(User.full_name)
    if department_id:
        stmt = stmt.where(User.department_id == department_id)
    return [_user_out(u) for u in db.scalars(stmt)]


@router.post("/users", response_model=s.UserOut, tags=["users"])
def create_user(body: s.UserIn, db: Session = Depends(get_db), u: User = Depends(require("user:write"))):
    roles = _roles_for(db, u, body.role_ids)
    data = body.model_dump(exclude={"password", "role_ids"})
    user = User(**data, hashed_password=hash_password(body.password))
    user.roles = roles
    db.add(user)
    commit(db)
    audit(db, u, "create", "user", user.id, new={**data, "roles": [r.name for r in roles]})
    commit(db)
    return _user_out(user)


@router.patch("/users/{user_id}", response_model=s.UserOut, tags=["users"])
def update_user(user_id: int, body: s.UserUpdate, db: Session = Depends(get_db), u: User = Depends(require("user:write"))):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.is_superuser and not u.is_superuser:
        raise HTTPException(403, "Only a super administrator can modify a super administrator account")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("is_active") is False:
        if user.id == u.id:
            raise HTTPException(400, "You cannot deactivate your own account")
        if user.is_superuser and not db.scalar(select(User.id).where(
                User.is_superuser.is_(True), User.is_active.is_(True), User.id != user.id)):
            raise HTTPException(400, "Cannot deactivate the last active super administrator")
    if "role_ids" in changes and user.id == u.id and not u.is_superuser:
        raise HTTPException(403, "You cannot change your own roles")
    fields = ["full_name", "email", "employee_code", "designation", "department_id", "is_active"]
    old = {**snapshot(user, fields), "roles": [r.name for r in user.roles]}
    if "role_ids" in changes:
        user.roles = _roles_for(db, u, changes.pop("role_ids") or [])
    pw = changes.pop("password", None)
    if pw:
        user.hashed_password = hash_password(pw)
        guard.register_success(user.email)  # a reset also clears any lockout
    for k, v in changes.items():
        setattr(user, k, v)
    audit(db, u, "update", "user", user.id, old=old, new={**snapshot(user, fields), "roles": [r.name for r in user.roles]})
    if pw:
        audit(db, u, "password_reset", "user", user.id)
    commit(db)
    return _user_out(user)


@router.post("/users/{user_id}/unlock", tags=["users"])
def unlock_user(user_id: int, db: Session = Depends(get_db), u: User = Depends(require("user:write"))):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    guard.register_success(user.email)
    audit(db, u, "unlock", "user", user.id)
    commit(db)
    return {"ok": True}


# ---------- Suppliers ----------
SUP_FIELDS = ["code", "name", "contact_person", "email", "phone", "address", "license_no", "is_active"]


@router.get("/suppliers", response_model=list[s.SupplierOut], tags=["suppliers"])
def list_suppliers(q: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("supplier:read"))):
    stmt = select(Supplier).order_by(Supplier.name)
    if q:
        stmt = stmt.where(Supplier.name.ilike(f"%{q}%") | Supplier.code.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.post("/suppliers", response_model=s.SupplierOut, tags=["suppliers"])
def create_supplier(body: s.SupplierIn, db: Session = Depends(get_db), u: User = Depends(require("supplier:write"))):
    sup = Supplier(**body.model_dump())
    db.add(sup)
    commit(db)
    audit(db, u, "create", "supplier", sup.id, new=snapshot(sup, SUP_FIELDS))
    commit(db)
    return sup


@router.put("/suppliers/{sid}", response_model=s.SupplierOut, tags=["suppliers"])
def update_supplier(sid: int, body: s.SupplierIn, db: Session = Depends(get_db), u: User = Depends(require("supplier:write"))):
    sup = db.get(Supplier, sid)
    if not sup:
        raise HTTPException(404, "Supplier not found")
    old = snapshot(sup, SUP_FIELDS)
    for k, v in body.model_dump().items():
        setattr(sup, k, v)
    audit(db, u, "update", "supplier", sid, old=old, new=snapshot(sup, SUP_FIELDS))
    commit(db)
    return sup


# ---------- Materials ----------
MAT_FIELDS = ["code", "name", "category_id", "unit", "reorder_level", "storage_conditions",
              "shelf_life_months", "is_finished_product", "is_active"]


@router.get("/material-categories", response_model=list[s.CategoryOut], tags=["materials"])
def list_categories(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.scalars(select(MaterialCategory).order_by(MaterialCategory.name)).all()


@router.get("/materials", response_model=list[s.MaterialOut], tags=["materials"])
def list_materials(q: str | None = None, db: Session = Depends(get_db), _: User = Depends(require("material:read"))):
    stmt = select(Material).order_by(Material.code)
    if q:
        stmt = stmt.where(Material.name.ilike(f"%{q}%") | Material.code.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.post("/materials", response_model=s.MaterialOut, tags=["materials"])
def create_material(body: s.MaterialIn, db: Session = Depends(get_db), u: User = Depends(require("material:write"))):
    m = Material(**body.model_dump())
    db.add(m)
    commit(db)
    audit(db, u, "create", "material", m.id, new=snapshot(m, MAT_FIELDS))
    commit(db)
    return m


@router.put("/materials/{mid}", response_model=s.MaterialOut, tags=["materials"])
def update_material(mid: int, body: s.MaterialIn, db: Session = Depends(get_db), u: User = Depends(require("material:write"))):
    m = db.get(Material, mid)
    if not m:
        raise HTTPException(404, "Material not found")
    old = snapshot(m, MAT_FIELDS)
    if (body.unit != m.unit or body.is_finished_product != m.is_finished_product) and \
            db.scalar(select(MaterialBatch.id).where(MaterialBatch.material_id == m.id).limit(1)):
        raise HTTPException(409, "Unit and product type cannot be changed once batches exist for this material")
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    audit(db, u, "update", "material", mid, old=old, new=snapshot(m, MAT_FIELDS))
    commit(db)
    return m


# ---------- Audit trail (read-only; no update/delete endpoints exist) ----------
@router.get("/audit-logs", tags=["audit"])
def list_audit(entity: str | None = None, user_id: int | None = None, date_from: date | None = None,
               date_to: date | None = None, limit: int = 200, db: Session = Depends(get_db),
               _: User = Depends(require("audit:read"))):
    stmt = select(AuditLog, User.full_name, User.employee_code).outerjoin(User, User.id == AuditLog.user_id)         .order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if entity:
        stmt = stmt.where(AuditLog.entity == entity)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if date_from:
        stmt = stmt.where(AuditLog.timestamp >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
    if date_to:
        stmt = stmt.where(AuditLog.timestamp < datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc))
    return [{"id": a.id, "user_id": a.user_id, "user_name": name, "employee_code": code, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "old_values": a.old_values, "new_values": a.new_values, "timestamp": a.timestamp}
            for a, name, code in db.execute(stmt)]


# ---------- Dashboard ----------
@router.get("/dashboard/summary", tags=["dashboard"])
def summary(db: Session = Depends(get_db), _: User = Depends(current_user)):
    from sqlalchemy import func
    count = lambda m, *w: db.scalar(select(func.count()).select_from(m).where(*w)) or 0
    return {
        "employees": count(User, User.is_active.is_(True)),
        "departments": count(Department),
        "suppliers": count(Supplier, Supplier.is_active.is_(True)),
        "materials": count(Material, Material.is_finished_product.is_(False)),
        "finished_products": count(Material, Material.is_finished_product.is_(True)),
        "pending_inspections": count(Inspection, Inspection.status.in_(("pending", "tested"))),
        "open_deviations": count(Deviation, Deviation.status != "closed"),
        "batches_in_quarantine": count(MaterialBatch, MaterialBatch.status == "quarantine", MaterialBatch.quantity > 0),
        "active_orders": count(ManufacturingOrder, ManufacturingOrder.status.in_(("authorized", "in_progress"))),
        "completed_orders": count(ManufacturingOrder, ManufacturingOrder.status == "completed"),
        "pending_dispatches": count(DispatchOrder, DispatchOrder.status == "allocated"),
        "delivered_dispatches": count(DispatchOrder, DispatchOrder.status == "delivered"),
    }
