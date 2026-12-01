"""End-to-end check of Phase 4 (quality) + Phase 5 (production), using real non-admin users.
Run from backend/ after `python seed.py`:   python tests_phase45.py
Creates test records in the dev DB.
"""
import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)
FUT = str(date.today() + timedelta(days=700))


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


admin = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r["id"] for r in c.get("/api/roles", headers=admin).json()}


def mkuser(tag, role):
    email = f"{tag}{sfx}@pharmaerp.com"
    r = c.post("/api/users", headers=admin, json={"employee_code": f"T-{tag}{sfx}", "email": email, "full_name": tag,
                                                  "password": "Passw0rd!", "role_ids": [roles[role]]})
    check(f"create user {tag} ({role})", r.status_code == 200, r.text)
    return login(email, "Passw0rd!")


qc = mkuser("qc", "Quality Control Officer")
qa = mkuser("qa", "Quality Assurance Manager")
pm1 = mkuser("pm1", "Production Manager")
pm2 = mkuser("pm2", "Production Manager")

mats = {m["code"]: m for m in c.get("/api/materials", headers=admin).json()}
api_, exc, fg = mats["API-001"], mats["EXC-001"], mats["FG-001"]
sup = c.get("/api/suppliers", headers=admin).json()[0]
wh = c.get("/api/warehouses", headers=admin).json()[0]
tpl = {t["name"]: t for t in c.get("/api/quality/templates", headers=qc).json()}

# ---- stock in via PO (Phase 3 flow) ----
po = c.post("/api/purchase-orders", headers=admin, json={"supplier_id": sup["id"], "items": [
    {"material_id": api_["id"], "quantity": 100}, {"material_id": exc["id"], "quantity": 200},
    {"material_id": api_["id"], "quantity": 10}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=admin)
c.post(f"/api/purchase-orders/{po['id']}/approve", headers=admin)
it = po["items"]
r = c.post("/api/goods-receipts", headers=admin, json={"po_id": po["id"], "warehouse_id": wh["id"], "items": [
    {"po_item_id": it[0]["id"], "quantity": 100, "supplier_batch_no": f"A-{sfx}", "expiry_date": FUT},
    {"po_item_id": it[1]["id"], "quantity": 200, "supplier_batch_no": f"E-{sfx}", "expiry_date": FUT},
    {"po_item_id": it[2]["id"], "quantity": 10, "supplier_batch_no": f"X-{sfx}", "expiry_date": FUT}]})
check("goods receipt ok", r.status_code == 200, r.text)
bt = {b["supplier_batch_no"]: b for b in c.get("/api/stock/batches", headers=admin, params={"q": sfx}).json()}
b_api, b_exc, b_bad = bt[f"A-{sfx}"], bt[f"E-{sfx}"], bt[f"X-{sfx}"]

# ---- Phase 4: permissions + incoming inspection ----
check("production manager cannot read quality-approve actions", c.post("/api/quality/inspections", headers=pm1, json={"template_id": 1, "batch_id": b_api["id"]}).status_code == 403)
check("direct release blocked for non-superuser", c.post(f"/api/stock/batches/{b_api['id']}/status", headers=qa, json={"status": "released"}).status_code == 403)
pend = c.get("/api/quality/inspections/pending-batches", headers=qc).json()
check("quarantined batches listed for QC", {b_api["id"], b_exc["id"]} <= {p["id"] for p in pend})

T_API = tpl["Incoming API – Standard"]
ins = c.post("/api/quality/inspections", headers=qc, json={"template_id": T_API["id"], "batch_id": b_api["id"]})
check("QC creates inspection", ins.status_code == 200, ins.text)
ins = ins.json()
check("duplicate open inspection blocked", c.post("/api/quality/inspections", headers=qc, json={"template_id": T_API["id"], "batch_id": b_api["id"]}).status_code == 409)
check("wrong-stage template blocked", c.post("/api/quality/inspections", headers=qc, json={"template_id": tpl["Finished – Tablet Release"]["id"], "batch_id": b_exc["id"]}).status_code == 400)
P = {p["name"]: p["id"] for p in T_API["parameters"]}
bad = [{"parameter_id": P["Assay"], "value": 90.0}, {"parameter_id": P["Moisture"], "value": 0.2}, {"parameter_id": P["Appearance"], "passed": True}]
r = c.put(f"/api/quality/inspections/{ins['id']}/results", headers=qc, json=bad).json()
check("out-of-spec result computed as failed", r["status"] == "tested" and [x for x in r["results"] if x["parameter"]["name"] == "Assay"][0]["passed"] is False)
check("QC cannot approve (no quality:approve)", c.post(f"/api/quality/inspections/{ins['id']}/decision", headers=qc, json={"decision": "approved"}).status_code == 403)
check("cannot approve failing inspection", c.post(f"/api/quality/inspections/{ins['id']}/decision", headers=qa, json={"decision": "approved"}).status_code == 400)
check("rejection needs remarks", c.post(f"/api/quality/inspections/{ins['id']}/decision", headers=qa, json={"decision": "rejected"}).status_code == 400)
bad[0]["value"] = 99.5
r = c.put(f"/api/quality/inspections/{ins['id']}/results", headers=qc, json=bad).json()
check("corrected result now passes", all(x["passed"] for x in r["results"]))
r = c.post(f"/api/quality/inspections/{ins['id']}/decision", headers=qa, json={"decision": "approved", "remarks": "OK"})
check("QA approves -> batch released", r.status_code == 200 and r.json()["batch"]["status"] == "released", r.text)
check("results locked after decision", c.put(f"/api/quality/inspections/{ins['id']}/results", headers=qc, json=bad).status_code == 409)

# self-approval blocked: QA is the inspector on the excipient batch
T_EXC = tpl["Incoming Excipient – Standard"]
ins2 = c.post("/api/quality/inspections", headers=qa, json={"template_id": T_EXC["id"], "batch_id": b_exc["id"]}).json()
PE = {p["name"]: p["id"] for p in T_EXC["parameters"]}
c.put(f"/api/quality/inspections/{ins2['id']}/results", headers=qa, json=[
    {"parameter_id": PE["Identification"], "passed": True}, {"parameter_id": PE["Loss on drying"], "value": 3.0}])
check("inspector cannot approve own inspection (403)", c.post(f"/api/quality/inspections/{ins2['id']}/decision", headers=qa, json={"decision": "approved"}).status_code == 403)
r = c.post(f"/api/quality/inspections/{ins2['id']}/decision", headers=admin, json={"decision": "approved"})
check("admin override approves excipient", r.status_code == 200 and r.json()["batch"]["status"] == "released")

# rejection path
ins3 = c.post("/api/quality/inspections", headers=qc, json={"template_id": T_API["id"], "batch_id": b_bad["id"]}).json()
c.put(f"/api/quality/inspections/{ins3['id']}/results", headers=qc, json=[
    {"parameter_id": P["Assay"], "value": 80}, {"parameter_id": P["Moisture"], "value": 2}, {"parameter_id": P["Appearance"], "passed": False}])
r = c.post(f"/api/quality/inspections/{ins3['id']}/decision", headers=qa, json={"decision": "rejected", "remarks": "Failed assay"})
check("rejection sets batch rejected", r.status_code == 200 and r.json()["batch"]["status"] == "rejected")

# ---- Deviation + CAPA ----
d = c.post("/api/quality/deviations", headers=qc, json={"title": "Assay OOS on supplier batch", "severity": "major", "batch_id": b_bad["id"]}).json()
check("deviation numbered", d["number"].startswith("DEV-"))
check("cannot close without root cause", c.patch(f"/api/quality/deviations/{d['id']}", headers=qc, json={"status": "closed"}).status_code == 400)
check("investigate with root cause", c.patch(f"/api/quality/deviations/{d['id']}", headers=qc, json={"status": "investigating", "root_cause": "Supplier process drift"}).status_code == 200)
check("major deviation needs a CAPA to close", c.patch(f"/api/quality/deviations/{d['id']}", headers=qc, json={"status": "closed"}).status_code == 400)
capa = c.post(f"/api/quality/deviations/{d['id']}/capas", headers=qc, json={"kind": "corrective", "action": "Audit supplier"}).json()
check("cannot close with unverified CAPA", c.patch(f"/api/quality/deviations/{d['id']}", headers=qc, json={"status": "closed"}).status_code == 400)
check("cannot verify before completion", c.post(f"/api/quality/capas/{capa['id']}/verify", headers=qa).status_code == 409)
c.post(f"/api/quality/capas/{capa['id']}/complete", headers=qc, json={"completion_notes": "Audit done"})
check("QA verifies CAPA", c.post(f"/api/quality/capas/{capa['id']}/verify", headers=qa).json()["status"] == "verified")
check("deviation closes", c.patch(f"/api/quality/deviations/{d['id']}", headers=qc, json={"status": "closed"}).json()["status"] == "closed")

# ---- Phase 5: formulation + manufacturing ----
fm = c.post("/api/production/formulations", headers=pm1, json={"product_id": fg["id"], "batch_size": 1000, "items": [
    {"material_id": api_["id"], "quantity": 10}, {"material_id": exc["id"], "quantity": 20}]})
check("formulation created (draft)", fm.status_code == 200 and fm.json()["status"] == "draft", fm.text)
fm = fm.json()
check("raw material as product rejected", c.post("/api/production/formulations", headers=pm1, json={"product_id": api_["id"], "batch_size": 1, "items": [{"material_id": exc["id"], "quantity": 1}]}).status_code == 400)
check("cannot approve own formulation", c.post(f"/api/production/formulations/{fm['id']}/approve", headers=pm1).status_code == 403)
check("second manager approves", c.post(f"/api/production/formulations/{fm['id']}/approve", headers=pm2).json()["status"] == "approved")
check("MO needs approved formulation", c.post("/api/production/orders", headers=pm2, json={"formulation_id": 99999, "planned_qty": 1}).status_code == 400)

mo = c.post("/api/production/orders", headers=pm2, json={"formulation_id": fm["id"], "planned_qty": 500}).json()
need = {r["code"]: r["required"] for r in mo["requirements"]}
check("requirements scaled by batch size", need["API-001"] == 5 and need["EXC-001"] == 10, str(need))
check("5 default stages", len(mo["stages"]) == 5)
av = c.get(f"/api/production/orders/{mo['id']}/availability", headers=pm2).json()
check("availability ok", av["ok"])
check("cannot authorize own MO", c.post(f"/api/production/orders/{mo['id']}/authorize", headers=pm2).status_code == 403)

big = c.post("/api/production/orders", headers=pm2, json={"formulation_id": fm["id"], "planned_qty": 10_000_000}).json()
r = c.post(f"/api/production/orders/{big['id']}/authorize", headers=pm1)
check("authorization blocked on shortage (409)", r.status_code == 409 and "short" in r.text, r.text)

mo = c.post(f"/api/production/orders/{mo['id']}/authorize", headers=pm1)
check("MO authorized with allocations", mo.status_code == 200 and len(mo.json()["allocations"]) >= 2, mo.text)
mo = mo.json()
summ = {x["code"]: x for x in c.get("/api/stock/summary", headers=admin).json()}
check("reserved stock excluded from available", summ["API-001"]["reserved"] >= 5)
alloc = {a["batch"]["id"]: (a["quantity"], a["batch"]["quantity"]) for a in mo["allocations"]}  # batch -> (reserved, stock before)
ab = next(iter(alloc))
check("cannot adjust below reserved", c.post(f"/api/stock/batches/{ab}/adjust", headers=admin, json={"quantity_change": -(alloc[ab][1] - 0.5), "reason": "test"}).status_code == 409)
check("stage action before start blocked", c.post(f"/api/production/orders/{mo['id']}/stages/1/start", headers=pm2).status_code == 409)
check("start MO", c.post(f"/api/production/orders/{mo['id']}/start", headers=pm2).json()["status"] == "in_progress")
check("stages must be in order", c.post(f"/api/production/orders/{mo['id']}/stages/2/start", headers=pm2).status_code == 409)
check("cannot complete before stages", c.post(f"/api/production/orders/{mo['id']}/complete", headers=pm2, json={
    "quantity_produced": 480, "mfg_date": str(date.today()), "warehouse_id": wh["id"]}).status_code == 409)

# in-process inspection during production
ip = c.post("/api/quality/inspections", headers=qc, json={"template_id": tpl["In-process – Tablet Compression"]["id"], "mo_id": mo["id"]})
check("in-process inspection on running MO", ip.status_code == 200, ip.text)
ip = ip.json()
PI = {p["name"]: p["id"] for p in ip["template"]["parameters"]}
c.put(f"/api/quality/inspections/{ip['id']}/results", headers=qc, json=[
    {"parameter_id": PI["Hardness"], "value": 7}, {"parameter_id": PI["Weight variation"], "value": 1.2}])
check("in-process approved", c.post(f"/api/quality/inspections/{ip['id']}/decision", headers=qa, json={"decision": "approved"}).json()["status"] == "approved")

for seq in range(1, 6):
    c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/start", headers=pm2)
    r = c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/complete", headers=pm2, json={"notes": f"stage {seq} ok"})
check("all stages completed", all(s["status"] == "done" for s in r.json()["stages"]))

r = c.post(f"/api/production/orders/{mo['id']}/complete", headers=pm2, json={
    "quantity_produced": 480, "quantity_rejected": 20, "quantity_reworked": 5,
    "mfg_date": str(date.today()), "warehouse_id": wh["id"]})
check("MO completed (expiry from shelf life)", r.status_code == 200 and r.json()["status"] == "completed", r.text)
done = r.json()
out_id = done["output_batch_id"]
out = [b for b in c.get("/api/stock/batches", headers=admin, params={"material_id": fg["id"]}).json() if b["id"] == out_id][0]
check("finished batch created in quarantine, qty 480", out["status"] == "quarantine" and out["quantity"] == 480)
after = {b["id"]: b["quantity"] for b in c.get("/api/stock/batches", headers=admin, params={"in_stock_only": "false"}).json()}
check("allocated raw batches reduced by consumed qty", all(abs(after[bid] - (before - res)) < 1e-6 for bid, (res, before) in alloc.items()), str(after))
check("rejected/reworked recorded", done["quantity_rejected"] == 20 and done["quantity_reworked"] == 5)
tx = c.get("/api/stock/transactions", headers=admin, params={"batch_id": ab}).json()
check("issue transaction references MO", any(t["type"] == "issue" and t["reference"] == done["mo_number"] for t in tx))

# finished-product release via QC
fi = c.post("/api/quality/inspections", headers=qc, json={"template_id": tpl["Finished – Tablet Release"]["id"], "batch_id": out_id}).json()
PF = {p["name"]: p["id"] for p in fi["template"]["parameters"]}
c.put(f"/api/quality/inspections/{fi['id']}/results", headers=qc, json=[
    {"parameter_id": PF["Assay"], "value": 99}, {"parameter_id": PF["Dissolution (30 min)"], "value": 92}, {"parameter_id": PF["Appearance"], "passed": True}])
r = c.post(f"/api/quality/inspections/{fi['id']}/decision", headers=qa, json={"decision": "approved"})
check("finished product released by QA", r.status_code == 200 and r.json()["batch"]["status"] == "released")

# cancel path releases reservation
mo2 = c.post("/api/production/orders", headers=pm2, json={"formulation_id": fm["id"], "planned_qty": 100}).json()
c.post(f"/api/production/orders/{mo2['id']}/authorize", headers=pm1)
check("cancel authorized MO", c.post(f"/api/production/orders/{mo2['id']}/cancel", headers=pm2).json()["status"] == "cancelled")
check("unauthenticated blocked", c.get("/api/production/orders").status_code == 401)
print("ALL PASSED")
