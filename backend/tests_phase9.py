"""Admin & edit round: employee/role administration, privilege-escalation guards, unlock, password reset,
role editor (and that re-seeding keeps customisations), master-data edits, in-process QC order list.
Run from backend/ after `python seed.py`:   python tests_phase9.py
"""
import os
import uuid

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient

import seed
from app.main import app

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw="Passw0rd!"):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


A = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r for r in c.get("/api/roles/detail", headers=A).json()}
rid = lambda name: roles[name]["id"]


def mkrole(name, perms):
    r = c.post("/api/roles", headers=A, json={"name": f"{name} {sfx}", "permissions": perms})
    assert r.status_code == 200, r.text
    return r.json()


def mkuser(tag, role_ids, headers=A):
    email = f"{tag}{sfx}@pharmaerp.com"
    r = c.post("/api/users", headers=headers, json={"employee_code": f"T-{tag}{sfx}", "email": email, "full_name": f"{tag} {sfx}",
                                                    "password": "Passw0rd!", "role_ids": role_ids})
    return r, email


# ---------- role list / permissions ----------
check("role detail lists permissions and flags admin roles as locked",
      roles["Super Administrator"]["locked"] and len(roles["Super Administrator"]["permissions"]) > 30 and not roles["Procurement Manager"]["locked"])
check("permission catalogue includes role:write", "role:write" in c.get("/api/permissions", headers=A).json())

hr_role = mkrole("HR Admin", ["user:read", "user:write"])
limited = mkrole("Limited", ["user:read"])
editor_role = mkrole("Role Editor", ["user:read", "role:write"])
check("duplicate role name rejected (409)", c.post("/api/roles", headers=A, json={"name": hr_role["name"], "permissions": []}).status_code == 409)
check("unknown permission rejected (400)", c.post("/api/roles", headers=A, json={"name": f"X {sfx}", "permissions": ["nope:nope"]}).status_code == 400)

r, hr_email = mkuser("hr", [hr_role["id"]])
check("admin creates an HR user", r.status_code == 200, r.text)
hr_id = r.json()["id"]
HR = login(hr_email)
r, ra_email = mkuser("roleadmin", [editor_role["id"]])
RA = login(ra_email)
ra_id = r.json()["id"]
r, lim_email = mkuser("limited", [limited["id"]])
lim_id = r.json()["id"]
LIM = login(lim_email)

# ---------- privilege-escalation guards ----------
check("HR cannot create roles (no role:write)", c.post("/api/roles", headers=HR, json={"name": f"Nope {sfx}", "permissions": []}).status_code == 403)
for admin_role in ("Super Administrator", "Company Administrator"):
    r, _ = mkuser("esc1", [rid(admin_role)], HR)
    check(f"HR cannot hand out '{admin_role}' (403)", r.status_code == 403, r.text)
r, _ = mkuser("esc2", [rid("Procurement Manager")], HR)
check("HR cannot assign a role holding permissions HR lacks (403)", r.status_code == 403 and "po:approve" in r.text, r.text)
r, emp_email = mkuser("emp", [limited["id"]], HR)
check("HR can create a user with a role within their own permissions", r.status_code == 200, r.text)
emp_id = r.json()["id"]
check("HR cannot edit a super administrator (403)", c.patch("/api/users/1", headers=HR, json={"full_name": "Hacked"}).status_code == 403)
check("HR cannot change their own roles (403)", c.patch(f"/api/users/{hr_id}", headers=HR, json={"role_ids": [limited["id"]]}).status_code == 403)
check("HR cannot deactivate themselves (400)", c.patch(f"/api/users/{hr_id}", headers=HR, json={"is_active": False}).status_code == 400)
check("admin cannot deactivate themselves (400)", c.patch("/api/users/1", headers=A, json={"is_active": False}).status_code == 400)
check("unknown role id rejected (400)", c.patch(f"/api/users/{emp_id}", headers=HR, json={"role_ids": [999999]}).status_code == 400)

# ---------- employee edits ----------
r = c.patch(f"/api/users/{emp_id}", headers=HR, json={"full_name": f"Renamed {sfx}", "designation": "Analyst", "employee_code": f"R-{sfx}", "email": f"renamed{sfx}@pharmaerp.com"})
check("HR edits name, designation, code and e-mail", r.status_code == 200 and r.json()["full_name"] == f"Renamed {sfx}" and r.json()["email"] == f"renamed{sfx}@pharmaerp.com", r.text)
emp_email = f"renamed{sfx}@pharmaerp.com"
check("duplicate e-mail rejected (409)", c.patch(f"/api/users/{emp_id}", headers=HR, json={"email": lim_email}).status_code == 409)
check("HR changes an employee's role", c.patch(f"/api/users/{emp_id}", headers=HR, json={"role_ids": [limited["id"]]}).status_code == 200)

# ---------- password reset ----------
check("weak reset password rejected (422)", c.patch(f"/api/users/{emp_id}", headers=HR, json={"password": "short"}).status_code == 422)
check("HR resets a password", c.patch(f"/api/users/{emp_id}", headers=HR, json={"password": "Reset12345"}).status_code == 200)
check("old password fails, new works", c.post("/api/auth/login", data={"username": emp_email, "password": "Passw0rd!"}).status_code == 401
      and c.post("/api/auth/login", data={"username": emp_email, "password": "Reset12345"}).status_code == 200)
logs = c.get("/api/audit-logs", headers=A, params={"entity": "user", "limit": 50}).json()
check("reset is audited and the password itself is never stored in the log",
      any(l["action"] == "password_reset" and str(emp_id) == l["entity_id"] for l in logs) and "Reset12345" not in str(logs))
check("role change is audited with names", any(l["new_values"] and "roles" in l["new_values"] for l in logs))

# ---------- lock / unlock ----------
for _ in range(5):
    c.post("/api/auth/login", data={"username": emp_email, "password": "wrong"})
check("locked account shows as locked in the user list", {u["id"]: u for u in c.get("/api/users", headers=HR).json()}[emp_id]["locked"] is True)
check("locked user cannot sign in (429)", c.post("/api/auth/login", data={"username": emp_email, "password": "Reset12345"}).status_code == 429)
check("HR unlocks the account", c.post(f"/api/users/{emp_id}/unlock", headers=HR).status_code == 200)
check("user can sign in again; no longer flagged", c.post("/api/auth/login", data={"username": emp_email, "password": "Reset12345"}).status_code == 200
      and {u["id"]: u for u in c.get("/api/users", headers=HR).json()}[emp_id]["locked"] is False)
check("unlock needs user:write (403)", c.post(f"/api/users/{emp_id}/unlock", headers=LIM).status_code == 403)
for _ in range(5):
    c.post("/api/auth/login", data={"username": emp_email, "password": "wrong"})
c.patch(f"/api/users/{emp_id}", headers=HR, json={"password": "Reset67890"})
check("a password reset also clears a lockout", c.post("/api/auth/login", data={"username": emp_email, "password": "Reset67890"}).status_code == 200)

# ---------- deactivation takes effect immediately ----------
EMP = login(emp_email, "Reset67890")
check("active user can call the API", c.get("/api/auth/me", headers=EMP).status_code == 200)
c.patch(f"/api/users/{emp_id}", headers=HR, json={"is_active": False})
check("deactivated user's existing token stops working at once (401)", c.get("/api/auth/me", headers=EMP).status_code == 401)

# ---------- role editor ----------
check("limited user cannot see purchase orders", c.get("/api/purchase-orders", headers=LIM).status_code == 403)
r = c.put(f"/api/roles/{limited['id']}/permissions", headers=RA, json={"permissions": ["user:read"]})
check("role editor can set permissions it does not escalate", r.status_code == 200)
check("role editor cannot grant a permission it lacks (403)", c.put(f"/api/roles/{limited['id']}/permissions", headers=RA, json={"permissions": ["user:read", "po:read"]}).status_code == 403)
c.put(f"/api/roles/{editor_role['id']}/permissions", headers=A, json={"permissions": ["user:read", "role:write", "po:read"]})
r = c.put(f"/api/roles/{limited['id']}/permissions", headers=RA, json={"permissions": ["user:read", "po:read"]})
check("role editor can grant permissions it holds", r.status_code == 200, r.text)
check("role change takes effect immediately for existing sessions", c.get("/api/purchase-orders", headers=LIM).status_code == 200)
check("cannot edit a role you hold yourself (403)", c.put(f"/api/roles/{editor_role['id']}/permissions", headers=RA, json={"permissions": ["user:read"]}).status_code == 403)
check("administrator roles cannot be edited (403)", c.put(f"/api/roles/{rid('Super Administrator')}/permissions", headers=A, json={"permissions": []}).status_code == 403)
check("unknown role 404", c.put("/api/roles/999999/permissions", headers=A, json={"permissions": []}).status_code == 404)
check("unknown permission 400", c.put(f"/api/roles/{limited['id']}/permissions", headers=A, json={"permissions": ["nope"]}).status_code == 400)
logs = c.get("/api/audit-logs", headers=A, params={"entity": "role", "limit": 20}).json()
check("role edits are audited with before/after", any(l["old_values"] and l["new_values"] and "permissions" in l["new_values"] for l in logs))

# re-seeding must keep customisations (built-in role)
mgmt = [r for r in c.get("/api/roles/detail", headers=A).json() if r["name"] == "Management / Read-only"][0]
before = mgmt["permissions"]
assert "report:read" in before
c.put(f"/api/roles/{mgmt['id']}/permissions", headers=A, json={"permissions": [p for p in before if p != "report:read"]})
seed.main()
after = [r for r in c.get("/api/roles/detail", headers=A).json() if r["name"] == "Management / Read-only"][0]["permissions"]
check("re-running the seed does not undo role customisations", "report:read" not in after)
c.put(f"/api/roles/{mgmt['id']}/permissions", headers=A, json={"permissions": before})  # restore

# ---------- master-data edits ----------
sup = c.post("/api/suppliers", headers=A, json={"code": f"S-{sfx}", "name": f"Edit Me {sfx}"}).json()
body = {"code": sup["code"], "name": f"Edited {sfx}", "phone": "123", "is_active": True}
r = c.put(f"/api/suppliers/{sup['id']}", headers=A, json=body)
check("supplier edited", r.status_code == 200 and r.json()["name"] == f"Edited {sfx}" and r.json()["phone"] == "123")
c.put(f"/api/suppliers/{sup['id']}", headers=A, json={**body, "is_active": False})
check("deactivated supplier cannot be used on a new PO (400)", c.post("/api/purchase-orders", headers=A, json={
    "supplier_id": sup["id"], "items": [{"material_id": 1, "quantity": 1}]}).status_code == 400)
c.put(f"/api/suppliers/{sup['id']}", headers=A, json={**body, "is_active": True})

mats = {m["code"]: m for m in c.get("/api/materials", headers=A).json()}
m = mats["API-001"]
mb = {"code": m["code"], "name": m["name"], "category_id": m["category"]["id"], "unit": m["unit"], "reorder_level": 150,
      "storage_conditions": "Cool, dry place", "shelf_life_months": m["shelf_life_months"], "is_finished_product": False, "is_active": True}
r = c.put(f"/api/materials/{m['id']}", headers=A, json=mb)
check("material edited (reorder level, storage)", r.status_code == 200 and r.json()["reorder_level"] == 150 and r.json()["storage_conditions"] == "Cool, dry place")
check("unit change blocked once batches exist (409)", c.put(f"/api/materials/{m['id']}", headers=A, json={**mb, "unit": "g"}).status_code == 409)
check("product-type change blocked once batches exist (409)", c.put(f"/api/materials/{m['id']}", headers=A, json={**mb, "is_finished_product": True}).status_code == 409)
c.put(f"/api/materials/{m['id']}", headers=A, json={**mb, "reorder_level": m["reorder_level"], "storage_conditions": m["storage_conditions"]})

cu = c.post("/api/distribution/customers", headers=A, json={"code": f"CU-{sfx}", "name": f"Cust {sfx}"}).json()
r = c.put(f"/api/distribution/customers/{cu['id']}", headers=A, json={"code": cu["code"], "name": f"Cust Edited {sfx}", "kind": "customer", "is_active": False})
check("customer edited and deactivated", r.status_code == 200 and r.json()["is_active"] is False and r.json()["kind"] == "customer")
check("deactivated customer cannot get a dispatch (400)", c.post("/api/distribution/dispatches", headers=A, json={
    "customer_id": cu["id"], "items": [{"material_id": mats["FG-001"]["id"], "quantity": 1}]}).status_code == 400)

# ---------- in-process QC: list of running orders ----------
qc_role = mkrole("QC viewer", ["quality:read"])
_, qc_email = mkuser("qcv", [qc_role["id"]])
QC = login(qc_email)
r = c.get("/api/quality/inspections/running-orders", headers=QC)
check("running orders list for in-process inspections", r.status_code == 200 and isinstance(r.json(), list))
check("running orders need quality:read (403)", c.get("/api/quality/inspections/running-orders", headers=LIM).status_code == 403)
print("ALL PASSED")
