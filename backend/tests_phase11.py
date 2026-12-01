"""Requisitions, supplier performance + documents, production plans, department rules, regulatory records,
qualifications, extended dashboard.
Run from backend/ after `python seed.py`:   python tests_phase11.py   (creates test records)
"""
import os
import uuid
from datetime import date, timedelta

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)
PDF = b"%PDF-1.4\n% test document\n%%EOF"


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


A = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r["id"] for r in c.get("/api/roles/detail", headers=A).json()}
depts = {d["name"]: d["id"] for d in c.get("/api/departments", headers=A).json()}
PW = "Passw0rd!"


def make_user(tag, role, dept):
    email = f"{tag}{sfx}@test.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"E{tag}{sfx}".upper()[:20], "email": email, "full_name": f"{tag} {sfx}",
                                              "password": PW, "department_id": depts[dept], "role_ids": [roles[role]]})
    assert r.status_code == 200, r.text
    return r.json()["id"], login(email, PW)


pm_id, PM = make_user("pm", "Production Manager", "Production")
pm2_id, PM2 = make_user("pm2", "Production Manager", "Production")
qa_id, QA = make_user("qa", "Quality Assurance Manager", "Quality Assurance")
proc_id, PROC = make_user("proc", "Procurement Manager", "Procurement")
mg_id, MG = make_user("mg", "Management / Read-only", "Administration")
qc_id, QC = make_user("qc", "Quality Control Officer", "Quality Control")

mats = {m["code"]: m for m in c.get("/api/materials", headers=A).json()}
api_id, exc_id, fg_id = mats["API-001"]["id"], mats["EXC-001"]["id"], mats["FG-001"]["id"]

# ---------------- Purchase requisitions ----------------
print("--- requisitions")
r = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": api_id, "quantity": 25}], "justification": "Batch run"})
check("department user raises a requisition", r.status_code == 200 and r.json()["pr_number"].startswith("PR-")
      and r.json()["department"] == "Production", r.text)
pr = r.json()
check("requisition for a finished product is rejected",
      c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": fg_id, "quantity": 1}]}).status_code == 400)
check("duplicate material lines are rejected",
      c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": api_id, "quantity": 1}, {"material_id": api_id, "quantity": 2}]}).status_code == 400)
check("zero quantity is rejected",
      c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": api_id, "quantity": 0}]}).status_code == 422)
check("cannot approve a draft", c.post(f"/api/requisitions/{pr['id']}/approve", headers=PM2).status_code == 409)
check("only the requester submits", c.post(f"/api/requisitions/{pr['id']}/submit", headers=PM2).status_code == 403)
check("requester submits", c.post(f"/api/requisitions/{pr['id']}/submit", headers=PM).json()["status"] == "pending_approval")
check("segregation of duties: requester cannot approve own", c.post(f"/api/requisitions/{pr['id']}/approve", headers=PM).status_code == 403)
check("other department cannot even see it (department rule)", c.get(f"/api/requisitions/{pr['id']}", headers=QC).status_code == 404)
check("other department's list excludes it", pr["id"] not in [x["id"] for x in c.get("/api/requisitions", headers=QC).json()])
check("reject needs a comment",
      c.post(f"/api/requisitions/{pr['id']}/reject", headers=PM2, json={}).status_code == 400)
r = c.post(f"/api/requisitions/{pr['id']}/approve", headers=PM2, json={"comment": "ok"})
check("same-department approver approves", r.status_code == 200 and r.json()["status"] == "approved", r.text)
check("approved requisition visible to procurement", c.get(f"/api/requisitions/{pr['id']}", headers=PROC).status_code == 200)
check("cannot convert without po:write", c.post(f"/api/requisitions/{pr['id']}/convert", headers=PM2, json={"supplier_id": 1}).status_code == 403)

sup = c.post("/api/suppliers", headers=A, json={"code": f"S{sfx}", "name": f"Perf Supplier {sfx}"}).json()
exp = (date.today() + timedelta(days=30)).isoformat()
r = c.post(f"/api/requisitions/{pr['id']}/convert", headers=PROC, json={"supplier_id": sup["id"], "expected_date": exp, "prices": {str(api_id): 12.5}})
check("procurement converts it into a PO", r.status_code == 200 and r.json()["status"] == "converted" and r.json()["po_number"], r.text)
po = c.get(f"/api/purchase-orders/{r.json()['po_id']}", headers=PROC).json()
check("PO is a draft with the requisition's items, price and expected date",
      po["status"] == "draft" and po["items"][0]["quantity"] == 25 and po["items"][0]["unit_price"] == 12.5
      and po["expected_date"] == exp and pr["pr_number"] in po["notes"], po)
check("cannot convert twice", c.post(f"/api/requisitions/{pr['id']}/convert", headers=PROC, json={"supplier_id": sup["id"]}).status_code == 409)
check("cannot cancel a converted requisition", c.post(f"/api/requisitions/{pr['id']}/cancel", headers=PM).status_code == 409)

r2 = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": exc_id, "quantity": 5}]}).json()
c.post(f"/api/requisitions/{r2['id']}/submit", headers=PM)
check("approver from another department is blocked by the department rule",
      c.post(f"/api/requisitions/{r2['id']}/approve", headers=QA).status_code in (403, 404))
check("reject with a comment", c.post(f"/api/requisitions/{r2['id']}/reject", headers=PM2, json={"comment": "not needed"}).json()["status"] == "rejected")
r3 = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": exc_id, "quantity": 5}]}).json()
check("requester cancels own draft", c.post(f"/api/requisitions/{r3['id']}/cancel", headers=PM).json()["status"] == "cancelled")
check("management (dept:all) sees every department's requisitions", {pr["id"], r2["id"]} <= {x["id"] for x in c.get("/api/requisitions", headers=MG).json()})

# ---------------- Supplier performance + documents ----------------
print("--- supplier performance / documents")
perf0 = c.get(f"/api/suppliers/{sup['id']}/performance", headers=A).json()
check("no data yet -> metrics are null, not 0 %", perf0["score"] is None and perf0["on_time_pct"] is None and perf0["rejection_pct"] is None, perf0)

whs = c.get("/api/warehouses", headers=A).json()
wh = whs[0]
po2 = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "expected_date": (date.today() + timedelta(days=5)).isoformat(),
                                                         "items": [{"material_id": api_id, "quantity": 10, "unit_price": 1}, {"material_id": exc_id, "quantity": 10, "unit_price": 1}]}).json()
c.post(f"/api/purchase-orders/{po2['id']}/submit", headers=PROC)
check("PO approved by admin", c.post(f"/api/purchase-orders/{po2['id']}/approve", headers=A).json()["status"] == "approved")
r = c.post("/api/goods-receipts", headers=A, json={"po_id": po2["id"], "warehouse_id": wh["id"], "items": [
    {"po_item_id": i["id"], "quantity": 10, "supplier_batch_no": f"SB{sfx}{n}", "expiry_date": (date.today() + timedelta(days=365)).isoformat()}
    for n, i in enumerate(po2["items"])]})
check("goods received on time", r.status_code == 200, r.text)
batches = [b for b in c.get("/api/stock/batches?status=quarantine", headers=A).json() if (b["supplier_batch_no"] or "").startswith(f"SB{sfx}")]
check("two quarantined batches", len(batches) == 2)
check("release one batch", c.post(f"/api/stock/batches/{batches[0]['id']}/status", headers=A, json={"status": "released", "reason": "QC ok"}).status_code == 200)
check("reject the other", c.post(f"/api/stock/batches/{batches[1]['id']}/status", headers=A, json={"status": "rejected", "reason": "failed assay"}).status_code == 200)
perf = c.get(f"/api/suppliers/{sup['id']}/performance", headers=A).json()
check("on-time 100 %, fill rate 100 %, rejection 50 %, score 80", perf["on_time_pct"] == 100 and perf["fill_rate_pct"] == 100
      and perf["rejection_pct"] == 50 and perf["score"] == 80.0, perf)
allp = {p["supplier_id"]: p for p in c.get("/api/suppliers/performance", headers=A).json()}
check("all-supplier performance list includes it", sup["id"] in allp and allp[sup["id"]]["name"].startswith("Perf Supplier"))

soon = (date.today() + timedelta(days=10)).isoformat()
files = lambda name=f"licence.pdf", data=PDF: {"file": (name, data, "application/pdf")}
r = c.post(f"/api/suppliers/{sup['id']}/documents", headers=A, data={"doc_type": "Licence", "title": "Mfg licence", "reference_no": "L-1", "expiry_date": soon}, files=files())
check("supplier licence uploaded and flagged as expiring soon", r.status_code == 200 and r.json()["validity"] == "expiring soon", r.text)
did = r.json()["id"]
check("bad document type rejected", c.post(f"/api/suppliers/{sup['id']}/documents", headers=A, data={"doc_type": "Nope", "title": "x"}, files=files()).status_code == 400)
check("file content must match extension", c.post(f"/api/suppliers/{sup['id']}/documents", headers=A, data={"doc_type": "Other", "title": "x"}, files=files("a.pdf", b"not a pdf")).status_code == 400)
check("expiry before issue rejected", c.post(f"/api/suppliers/{sup['id']}/documents", headers=A,
                                             data={"doc_type": "Other", "title": "x", "issued_date": soon, "expiry_date": "2000-01-01"}, files=files()).status_code == 400)
check("read-only user cannot upload", c.post(f"/api/suppliers/{sup['id']}/documents", headers=MG, data={"doc_type": "Other", "title": "x"}, files=files()).status_code == 403)
d = c.get(f"/api/suppliers/documents/{did}/download", headers=MG)
check("read-only user can download; bytes are intact", d.status_code == 200 and d.content == PDF)
check("documents listed", [x["id"] for x in c.get(f"/api/suppliers/{sup['id']}/documents", headers=MG).json()] == [did])
check("expiring supplier document raises a notification",
      any(i["category"] == "Suppliers" for i in c.get("/api/notifications", headers=A).json()["items"]))

# ---------------- Production plans ----------------
print("--- production plans")
f = c.post("/api/production/formulations", headers=PM, json={"product_id": fg_id, "batch_size": 1000, "items": [{"material_id": api_id, "quantity": 100}]})
check("formulation drafted", f.status_code == 200, f.text)
today = date.today()
body = {"product_id": fg_id, "planned_qty": 5000, "planned_start": (today + timedelta(days=3)).isoformat(), "planned_end": (today + timedelta(days=6)).isoformat()}
if not c.get("/api/production/formulations?status=approved&product_id=%d" % fg_id, headers=A).json():
    check("plan blocked while the product has no approved formulation", c.post("/api/production/plans", headers=PM, json=body).status_code == 400)
    check("admin approves the formulation", c.post(f"/api/production/formulations/{f.json()['id']}/approve", headers=A).status_code == 200)
check("raw material cannot be planned", c.post("/api/production/plans", headers=PM, json={**body, "product_id": api_id}).status_code == 400)
check("end before start rejected", c.post("/api/production/plans", headers=PM, json={**body, "planned_end": (today).isoformat()}).status_code == 400)
r = c.post("/api/production/plans", headers=PM, json=body)
check("plan created in the planner's department", r.status_code == 200 and r.json()["plan_number"].startswith("PLAN-") and r.json()["department"] == "Production", r.text)
plan = r.json()
check("cannot create an order from an unapproved plan", c.post(f"/api/production/plans/{plan['id']}/create-order", headers=PM).status_code == 409)
check("segregation of duties: planner cannot approve own plan", c.post(f"/api/production/plans/{plan['id']}/approve", headers=PM).status_code == 403)
check("other department (QA, no dept:all) cannot see it", plan["id"] not in [p["id"] for p in c.get("/api/production/plans", headers=QA).json()])
check("management with dept:all sees it", plan["id"] in [p["id"] for p in c.get("/api/production/plans", headers=MG).json()])
check("same department sees it", plan["id"] in [p["id"] for p in c.get("/api/production/plans", headers=PM2).json()])
check("admin sees it", plan["id"] in [p["id"] for p in c.get("/api/production/plans", headers=A).json()])
check("colleague approves", c.post(f"/api/production/plans/{plan['id']}/approve", headers=PM2).json()["status"] == "approved")
r = c.post(f"/api/production/plans/{plan['id']}/create-order", headers=PM)
check("approved plan becomes a manufacturing order", r.status_code == 200 and r.json()["status"] == "ordered" and r.json()["mo_number"] and r.json()["mo_status"] == "planned", r.text)
mo = c.get(f"/api/production/orders/{r.json()['mo_id']}", headers=PM).json()
check("order carries the plan's product, quantity and start", mo["planned_qty"] == 5000 and mo["planned_start"] == body["planned_start"] and mo["product"]["code"] == "FG-001")
check("cannot order the same plan twice", c.post(f"/api/production/plans/{plan['id']}/create-order", headers=PM).status_code == 409)
check("an ordered plan cannot be cancelled", c.post(f"/api/production/plans/{plan['id']}/cancel", headers=PM).status_code == 409)

late = c.post("/api/production/plans", headers=PM, json={**body, "planned_start": (today - timedelta(days=5)).isoformat(), "planned_end": (today - timedelta(days=2)).isoformat()}).json()
check("plan past its start date with no order is flagged delayed",
      next(p for p in c.get("/api/production/plans", headers=PM).json() if p["id"] == late["id"])["delayed"] is True)
check("planner cancels a draft plan", c.post(f"/api/production/plans/{late['id']}/cancel", headers=PM).json()["status"] == "cancelled")
check("cancelled plans are not delayed", next(p for p in c.get("/api/production/plans", headers=PM).json() if p["id"] == late["id"])["delayed"] is False)
p2 = c.post("/api/production/plans", headers=PM, json={**body, "planned_start": (today + timedelta(days=4)).isoformat()}).json()
c.post(f"/api/production/plans/{p2['id']}/approve", headers=PM2)
check("overlapping approved plans are reported as a capacity hint",
      plan["plan_number"] in next(p for p in c.get("/api/production/plans", headers=PM).json() if p["id"] == p2["id"])["overlaps_with"])
check("manufacturing orders still work directly (refactor check)",
      c.post("/api/production/orders", headers=PM, json={"formulation_id": mo["formulation_id"], "planned_qty": 1000}).status_code == 200)

# ---------------- Regulatory records & inspection documents ----------------
print("--- regulatory records")
reg = c.post("/api/documents", headers=A, data={"title": f"FDA inspection {sfx}", "category": "Inspection", "authority": "State FDA",
                                                 "reference_no": "INS-77", "valid_until": soon}, files=files("report.pdf"))
check("inspection record stored with authority, reference and due date", reg.status_code == 200 and reg.json()["authority"] == "State FDA"
      and reg.json()["reference_no"] == "INS-77" and reg.json()["valid_until"] == soon and reg.json()["doc_number"].startswith("DOC-"), reg.text)
check("unknown category still rejected", c.post("/api/documents", headers=A, data={"title": "x", "category": "Bogus"}, files=files()).status_code == 400)
check("category filter finds it", reg.json()["id"] in [d["id"] for d in c.get("/api/documents?category=Inspection", headers=A).json()])
check("due regulatory record raises a notification", any(i["category"] == "Regulatory" for i in c.get("/api/notifications", headers=A).json()["items"]))
check("regular documents (no regulatory fields) still work",
      c.post("/api/documents", headers=A, data={"title": f"Plain {sfx}", "category": "SOP"}, files=files()).status_code == 200)

# ---------------- Qualifications ----------------
print("--- qualifications")
q = {"kind": "Certification", "title": "GMP basics", "issuing_body": "Pharma Institute", "obtained_date": "2024-01-10", "expiry_date": soon}
r = c.post("/api/qualifications", headers=MG, json=q)
check("an employee records their own qualification", r.status_code == 200 and r.json()["user_id"] == mg_id and r.json()["verified"] is False, r.text)
qid = r.json()["id"]
check("expiring qualification flagged", r.json()["validity"] == "expiring soon")
check("cannot record for someone else without qual:write", c.post("/api/qualifications", headers=MG, json={**q, "user_id": pm_id}).status_code == 403)
check("expiry before obtained rejected", c.post("/api/qualifications", headers=MG, json={**q, "obtained_date": "2025-01-01", "expiry_date": "2024-01-01"}).status_code == 400)
check("invalid kind rejected", c.post("/api/qualifications", headers=MG, json={**q, "kind": "Hobby"}).status_code == 422)
r = c.post("/api/qualifications", headers=QA, json={**q, "user_id": pm_id, "title": "Aseptic technique", "kind": "Authorisation", "expiry_date": None})
check("HR/QA records a qualification for an employee", r.status_code == 200 and r.json()["user_id"] == pm_id and r.json()["validity"] == "no expiry", r.text)
c.post("/api/qualifications", headers=QC, json={"kind": "Skill", "title": "Sampling technique"})
check("employee without qual permissions sees only their own", {x["user_id"] for x in c.get("/api/qualifications", headers=QC).json()} == {qc_id})
check("qual:write holder sees everyone's", {mg_id, pm_id} <= {x["user_id"] for x in c.get("/api/qualifications", headers=QA).json()})
check("segregation of duties: cannot verify own", c.post(f"/api/qualifications/{qid}/verify", headers=MG).status_code == 403)
check("employee without qual:write cannot verify", c.post(f"/api/qualifications/{qid}/verify", headers=PM).status_code == 403)
check("QA verifies", c.post(f"/api/qualifications/{qid}/verify", headers=QA).json()["verified"] is True)
check("employee cannot edit a verified record", c.put(f"/api/qualifications/{qid}", headers=MG, json={**q, "title": "changed"}).status_code == 403)
r = c.put(f"/api/qualifications/{qid}", headers=QA, json={**q, "title": "GMP basics (renewed)"})
check("authorised edit resets verification", r.status_code == 200 and r.json()["verified"] is False and r.json()["title"].endswith("(renewed)"))
check("another employee cannot see or edit it", c.put(f"/api/qualifications/{qid}", headers=QC, json=q).status_code == 404)
check("expiring qualification raises a notification for its owner", any(i["category"] == "Qualifications" for i in c.get("/api/notifications", headers=MG).json()["items"]))
audit = c.get("/api/audit-logs?entity=qualification", headers=A).json()
check("qualification changes are audited with old values", any(a["action"] == "update" and a["old_values"] for a in audit))

# ---------------- Dashboard ----------------
print("--- dashboard")
ov = c.get("/api/dashboard/overview", headers=A).json()
check("admin overview has every section",
      {"purchase_orders", "requisitions", "suppliers", "warehouse_stock", "plans", "departments", "regulatory", "qualifications"} <= set(ov), list(ov))
check("PO summary counts statuses and committed value", ov["purchase_orders"]["by_status"].get("approved", 0) + ov["purchase_orders"]["by_status"].get("received", 0) +
      ov["purchase_orders"]["by_status"].get("partially_received", 0) >= 1 and ov["purchase_orders"]["committed_value"] >= 20)
check("supplier ranking includes the scored supplier", any(s["name"] == sup["name"] and s["score"] == 80.0 for s in ov["suppliers"]["ranking"]))
check("warehouse stock lists the warehouse with batch counts", any(w["batches"] >= 1 for w in ov["warehouse_stock"]))
check("department summary has Production with open work", any(d["department"] == "Production" and d["open_plans"] >= 1 for d in ov["departments"]))
ovq = c.get("/api/dashboard/overview", headers=QC).json()
check("sections are limited to the viewer's permissions", "suppliers" not in ovq and "purchase_orders" not in ovq and "qualifications" not in ovq, list(ovq))
check("department-scoped requisition numbers for a department user", c.get("/api/dashboard/overview", headers=PM).json()["requisitions"]["pending_approval"] >= 0)

# ---------------- Existing behaviour unchanged ----------------
print("--- regression")
check("PO list still works", c.get("/api/purchase-orders", headers=A).status_code == 200)
check("PO without expected_date still works", c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": api_id, "quantity": 1}]}).status_code == 200)
check("supplier edit still works", c.put(f"/api/suppliers/{sup['id']}", headers=A, json={"code": sup["code"], "name": sup["name"] + " ", "is_active": True}).status_code == 200)
print("\nALL PHASE 11 CHECKS PASSED")
