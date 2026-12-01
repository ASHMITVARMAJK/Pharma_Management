from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ADMIN_ROLES, assert_can_grant, audit, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import Permission, Role, User

router = APIRouter(prefix="/api", tags=["roles"])


def _role_out(r: Role, users: int = 0):
    return {"id": r.id, "name": r.name, "permissions": sorted(p.code for p in r.permissions),
            "locked": r.name in ADMIN_ROLES, "users": users}


@router.get("/permissions")
def list_permissions(db: Session = Depends(get_db), _: User = Depends(require("user:read"))):
    return sorted(db.scalars(select(Permission.code)))


@router.get("/roles/detail")
def roles_detail(db: Session = Depends(get_db), _: User = Depends(require("user:read"))):
    counts: dict[int, int] = {}
    for u in db.scalars(select(User)):
        for r in u.roles:
            counts[r.id] = counts.get(r.id, 0) + 1
    return [_role_out(r, counts.get(r.id, 0)) for r in db.scalars(select(Role).order_by(Role.name))]


def _perms(db, codes: list[str]) -> list[Permission]:
    found = list(db.scalars(select(Permission).where(Permission.code.in_(codes)))) if codes else []
    unknown = set(codes) - {p.code for p in found}
    if unknown:
        raise HTTPException(400, "Unknown permission(s): " + ", ".join(sorted(unknown)))
    return found


class RoleIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    permissions: list[str] = []


@router.post("/roles")
def create_role(body: RoleIn, db: Session = Depends(get_db), u: User = Depends(require("role:write"))):
    if db.scalar(select(Role.id).where(Role.name == body.name.strip())):
        raise HTTPException(409, "A role with this name already exists")
    perms = _perms(db, body.permissions)
    assert_can_grant(u, {p.code for p in perms})
    r = Role(name=body.name.strip(), permissions=perms)
    db.add(r)
    commit(db)
    audit(db, u, "create", "role", r.id, new={"name": r.name, "permissions": sorted(p.code for p in perms)})
    commit(db)
    return _role_out(r)


class PermsIn(BaseModel):
    permissions: list[str]


@router.put("/roles/{rid}/permissions")
def set_role_permissions(rid: int, body: PermsIn, db: Session = Depends(get_db), u: User = Depends(require("role:write"))):
    r = db.get(Role, rid)
    if not r:
        raise HTTPException(404, "Role not found")
    if r.name in ADMIN_ROLES:
        raise HTTPException(403, "Administrator roles always hold every permission and cannot be edited")
    if not u.is_superuser and any(x.id == r.id for x in u.roles):
        raise HTTPException(403, "You cannot edit a role you hold yourself")
    perms = _perms(db, body.permissions)
    assert_can_grant(u, {p.code for p in perms})
    old = sorted(p.code for p in r.permissions)
    r.permissions = perms
    audit(db, u, "update", "role", r.id, old={"permissions": old}, new={"permissions": sorted(p.code for p in perms)})
    commit(db)
    return _role_out(r)
