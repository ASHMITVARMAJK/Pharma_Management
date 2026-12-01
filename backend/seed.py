"""Seed roles, permissions, departments, categories and an admin user.
Run:  python seed.py
"""
from sqlalchemy import select

import os

import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.session import Base, SessionLocal, engine
from app.models import (Customer, Department, Material, MaterialCategory, Permission, QualityTestParameter,
                        QualityTestTemplate, Role, StorageLocation, Supplier, User, Warehouse)

ALL_PERMS = ["user:read", "user:write", "supplier:read", "supplier:write",
             "material:read", "material:write", "audit:read",
             "po:read", "po:write", "po:approve", "inventory:read", "inventory:write",
             "inventory:adjust", "batch:release", "warehouse:write",
             "quality:read", "quality:write", "quality:approve",
             "production:read", "production:write", "production:approve",
             "dispatch:read", "dispatch:write", "dispatch:ship", "trace:read",
             "docs:read", "docs:write", "docs:approve", "docs:restricted", "report:read", "setting:write", "role:write",
             "pr:read", "pr:write", "pr:approve", "dept:all", "qual:read", "qual:write", "workflow:read", "workflow:write", "signature:read", "recall:read", "recall:write", "recall:approve"]

ROLES = {
    "Super Administrator": ALL_PERMS,
    "Company Administrator": ALL_PERMS,
    "Procurement Manager": ["supplier:read", "supplier:write", "material:read", "po:read", "po:write",
                            "po:approve", "inventory:read"],
    "Inventory Manager": ["material:read", "material:write", "supplier:read", "po:read", "inventory:read",
                          "inventory:write", "inventory:adjust", "warehouse:write", "trace:read"],
    "Production Manager": ["material:read", "inventory:read", "production:read", "production:write",
                           "production:approve", "quality:read", "trace:read"],
    "Quality Control Officer": ["material:read", "inventory:read", "quality:read", "quality:write", "trace:read"],
    "Quality Assurance Manager": ["material:read", "audit:read", "inventory:read", "quality:read",
                                  "quality:write", "quality:approve", "production:read", "trace:read", "dispatch:read"],
    "Warehouse Manager": ["material:read", "po:read", "inventory:read", "inventory:write", "warehouse:write",
                          "dispatch:read", "dispatch:ship", "trace:read"],
    "Distribution Manager": ["material:read", "inventory:read", "dispatch:read", "dispatch:write",
                             "dispatch:ship", "trace:read"],
    "Documentation Officer": ["audit:read"],
    "Management / Read-only": ["user:read", "supplier:read", "material:read", "audit:read", "po:read",
                               "inventory:read", "quality:read", "production:read", "dispatch:read", "trace:read"],
}
# Every role can read controlled documents; extras per role (superusers bypass checks entirely).
PR_BASIC = ["pr:read", "pr:write", "pr:approve"]
DOC_EXTRA = {
    "Documentation Officer": ["docs:write", "docs:restricted", "report:read", "audit:read", "qual:read", "qual:write", "signature:read"],
    "Quality Assurance Manager": ["docs:write", "docs:approve", "docs:restricted", "report:read", "qual:read", "qual:write", "signature:read"] + PR_BASIC,
    "Quality Control Officer": ["docs:write", "report:read"] + PR_BASIC,
    "Production Manager": ["docs:write", "report:read", "qual:read"] + PR_BASIC,
    "Management / Read-only": ["docs:restricted", "report:read", "pr:read", "dept:all", "qual:read"],
    "Procurement Manager": ["report:read", "dept:all"] + PR_BASIC, "Inventory Manager": ["report:read"] + PR_BASIC,
    "Warehouse Manager": ["report:read"] + PR_BASIC, "Distribution Manager": ["report:read"] + PR_BASIC,
}
RECALL_EXTRA = {
    "Quality Assurance Manager": ["recall:read", "recall:write", "recall:approve"], "Distribution Manager": ["recall:read", "recall:write"],
    "Warehouse Manager": ["recall:read"], "Production Manager": ["recall:read"], "Management / Read-only": ["recall:read"],
    "Quality Control Officer": ["recall:read"],
}
for _role, _codes in ROLES.items():
    if _role in ("Super Administrator", "Company Administrator"):
        continue
    ROLES[_role] = sorted(set(_codes) | {"docs:read"} | set(DOC_EXTRA.get(_role, [])) | set(RECALL_EXTRA.get(_role, [])))

DEPARTMENTS = ["Administration", "Procurement", "Inventory", "Production", "Quality Control",
               "Quality Assurance", "Warehouse", "Distribution", "Documentation"]
CATEGORIES = ["Active Pharmaceutical Ingredient", "Excipient", "Packaging Material", "Finished Product"]


def get_or_create(db, model, **kw):
    obj = db.scalar(select(model).filter_by(**kw))
    if not obj:
        obj = model(**kw)
        db.add(obj)
        db.flush()
    return obj


ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@pharmaerp.com")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@123")
SAMPLE = os.environ.get("SEED_SAMPLE_DATA", "true").lower() == "true"  # set false in production


def main():
    if os.environ.get("AUTO_CREATE_TABLES", "true").lower() == "true":
        Base.metadata.create_all(engine)
    with SessionLocal() as db:
        known = set(db.scalars(select(Permission.code)))
        perms = {c: get_or_create(db, Permission, code=c) for c in ALL_PERMS}
        new_codes = set(ALL_PERMS) - known
        for name, codes in ROLES.items():
            existing = db.scalar(select(Role).where(Role.name == name))
            if existing is None:  # brand-new role: start from the defaults
                db.add(Role(name=name, permissions=[perms[c] for c in codes]))
            elif name in ("Super Administrator", "Company Administrator"):  # always everything
                existing.permissions = [perms[c] for c in ALL_PERMS]
            else:
                # Keep whatever an administrator customised in the role editor; only hand out the defaults
                # of permissions that did not exist before this run (so upgrades still reach the roles).
                have = {p.code for p in existing.permissions}
                existing.permissions = [perms[c] for c in sorted(have | (set(codes) & new_codes))]
        for d in DEPARTMENTS:
            get_or_create(db, Department, name=d)
        cats = {c: get_or_create(db, MaterialCategory, name=c) for c in CATEGORIES}

        admin_dept = db.scalar(select(Department).where(Department.name == "Administration"))
        if not db.scalar(select(User).where(User.email == ADMIN_EMAIL)):
            db.add(User(employee_code="EMP-0001", email=ADMIN_EMAIL, full_name="System Administrator",
                        designation="Super Administrator", hashed_password=hash_password(ADMIN_PASSWORD),
                        is_superuser=True, department_id=admin_dept.id,
                        roles=[db.scalar(select(Role).where(Role.name == "Super Administrator"))]))
        if SAMPLE:
            # Demo data only. Test limits below are illustrative, NOT validated specifications.
            if not db.scalar(select(Supplier)):
                db.add(Supplier(code="SUP-001", name="Sample Chemicals Ltd", contact_person="A. Contact",
                                email="sales@example.com", license_no="LIC-0001"))
            if not db.scalar(select(Material)):
                db.add(Material(code="API-001", name="Paracetamol IP", category_id=cats[CATEGORIES[0]].id,
                                unit="kg", reorder_level=100, shelf_life_months=36))
                db.add(Material(code="EXC-001", name="Microcrystalline Cellulose", category_id=cats[CATEGORIES[1]].id,
                                unit="kg", reorder_level=200, shelf_life_months=48))
            if not db.scalar(select(Material).where(Material.code == "FG-001")):
                db.add(Material(code="FG-001", name="Paracetamol 500mg Tablets", unit="tab",
                                category_id=cats["Finished Product"].id, shelf_life_months=24, is_finished_product=True))
            defaults = [
                ("Incoming API – Standard", "incoming", [
                    ("Assay", "numeric", "%", 98.0, 102.0), ("Moisture", "numeric", "%", None, 0.5),
                    ("Appearance", "passfail", None, None, None)]),
                ("Incoming Excipient – Standard", "incoming", [
                    ("Identification", "passfail", None, None, None), ("Loss on drying", "numeric", "%", None, 6.0)]),
                ("In-process – Tablet Compression", "in_process", [
                    ("Hardness", "numeric", "kp", 4.0, 10.0), ("Weight variation", "numeric", "%", -5.0, 5.0)]),
                ("Finished – Tablet Release", "finished", [
                    ("Assay", "numeric", "%", 95.0, 105.0), ("Dissolution (30 min)", "numeric", "%", 80.0, None),
                    ("Appearance", "passfail", None, None, None)]),
            ]
            for name, stage, params in defaults:
                if not db.scalar(select(QualityTestTemplate).where(QualityTestTemplate.name == name)):
                    db.add(QualityTestTemplate(name=name, stage=stage, parameters=[
                        QualityTestParameter(name=n, kind=k, unit=un, min_value=lo, max_value=hi) for n, k, un, lo, hi in params]))
            db.flush()
            wh = get_or_create(db, Warehouse, code="WH-01", name="Main Warehouse")
            for loc in ("RM-A1", "RM-A2", "FG-B1"):
                get_or_create(db, StorageLocation, warehouse_id=wh.id, code=loc)
            get_or_create(db, Customer, code="CUST-001", name="Sample Distributors Pvt Ltd", kind="distributor")
        db.commit()
    print(f"Seeded. Admin login: {ADMIN_EMAIL}" + (" / Admin@123  (change this password!)" if ADMIN_PASSWORD == "Admin@123" else ""))


if __name__ == "__main__":
    main()
