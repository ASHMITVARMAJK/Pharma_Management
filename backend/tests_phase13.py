"""Batch labels (QR + Code 128 PDF), scan look-up, dispatch pick verification by scanning, optional "scan before ship" policy.
Run from backend/ after `python seed.py`:   python tests_phase13.py   (creates test records)
"""
import os
import re
import uuid
from datetime import date, timedelta

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {ascii(extra)[:400]}"))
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
proc_id, PROC = make_user("proc", "Procurement Manager", "Procurement")
wm_id, WM = make_user("wm", "Warehouse Manager", "Administration")
future = lambda d: (date.today() + timedelta(days=d)).isoformat()
W0 = c.get("/api/warehouses", headers=A).json()[0]["id"]
whs = c.get("/api/warehouses", headers=A).json()
if len(whs) < 2:
    c.post("/api/warehouses", headers=A, json={"code": f"W13{sfx}", "name": "Test warehouse 2"})
    whs = c.get("/api/warehouses", headers=A).json()
W1 = whs[1]["id"]


def pdf_text(content):
    """Pages and the text drawn on them (the label PDFs are written uncompressed)."""
    return len(re.findall(rb"/Type /Page[^s]", content)), content.decode("latin-1")


# ---------------- set-up: raw material received, plus two finished batches with different expiry ----------------
raw = c.post("/api/materials", headers=A, json={"code": f"R13{sfx}", "name": f"Label test API {sfx}", "unit": "kg"}).json()
fg = c.post("/api/materials", headers=A, json={"code": f"F13{sfx}", "name": f"Label test tablet {sfx}", "unit": "tab",
                                               "is_finished_product": True, "shelf_life_months": 24}).json()
sup = c.post("/api/suppliers", headers=A, json={"code": f"S13{sfx}", "name": f"Label Supplier {sfx}"}).json()
po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "expected_date": future(5),
                                                       "items": [{"material_id": raw["id"], "quantity": 300, "unit_price": 1}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC)
c.post(f"/api/purchase-orders/{po['id']}/approve", headers=A)
SB = f"SUP-{sfx}-X1"
r = c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": W0, "items": [
    {"po_item_id": po["items"][0]["id"], "quantity": 300, "supplier_batch_no": SB, "expiry_date": future(300)}]})
check("raw material received", r.status_code == 200, r.text)
R = c.get(f"/api/stock/batches?material_id={raw['id']}", headers=A).json()[0]

# ---------------- Labels ----------------
print("--- labels")
check("labels need a login", c.get(f"/api/labels/batches?ids={R['id']}").status_code == 401)
r = c.get(f"/api/labels/batches?ids={R['id']}", headers=PM)
check("a label PDF is returned", r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF"), r.text[:200])
pages, txt = pdf_text(r.content)
mb = re.search(r"/MediaBox \[ ?0 0 ([\d.]+) ([\d.]+)", txt)
check("one page, 100 x 60 mm", pages == 1 and mb and abs(float(mb.group(1)) - 283.46) < 0.1 and abs(float(mb.group(2)) - 170.08) < 0.1, mb and mb.groups())
check("it prints the batch number, material and the status as printed",
      R["batch_number"] in txt and raw["code"] in txt and "QUARANTINE" in txt and f"Supplier batch: {SB}" in txt)
check("it carries a QR code and a Code 128 barcode (vector graphics, not text only)", txt.count(" re") > 100 or txt.count(" re\n") > 100, txt.count(" re"))
check("released batch prints a RELEASED banner",
      c.post(f"/api/stock/batches/{R['id']}/status", headers=A, json={"status": "released", "reason": "ok"}).status_code == 200
      and "RELEASED" in pdf_text(c.get(f"/api/labels/batches?ids={R['id']}", headers=A).content)[1])
pages, _ = pdf_text(c.get(f"/api/labels/batches?ids={R['id']}&copies=3", headers=A).content)
check("copies=3 gives three label pages (one per container)", pages == 3, pages)
pages, _ = pdf_text(c.get(f"/api/labels/batches?ids={R['id']}&copies=9&layout=sheet", headers=A).content)
check("A4 sheet layout holds 8 labels per page (9 labels -> 2 pages)", pages == 2, pages)
check("bad layout is rejected", c.get(f"/api/labels/batches?ids={R['id']}&layout=poster", headers=A).status_code == 422)
check("non-numeric ids rejected", c.get("/api/labels/batches?ids=abc", headers=A).status_code == 400)
check("unknown batch id -> 404", c.get("/api/labels/batches?ids=99999999", headers=A).status_code == 404)
check("more than 200 labels in one request is refused", c.get("/api/labels/batches?ids=" + ",".join(str(i) for i in range(1, 12)) + "&copies=20", headers=A).status_code == 400)
check("printing labels is audited", any(a["action"] == "print" and a["entity"] == "batch_label" and R["batch_number"] in (a["new_values"] or {}).get("batches", [])
                                        for a in c.get("/api/audit-logs?entity=batch_label", headers=A).json()))

# ---------------- Scan look-up ----------------
print("--- scan look-up")
check("look-up needs a login", c.get(f"/api/scan?code={R['batch_number']}").status_code == 401)
r = c.get("/api/scan", headers=WM, params={"code": R["batch_number"]})
s1 = r.json()
check("scanning the batch number returns the batch with its current status", r.status_code == 200 and s1["id"] == R["id"] and s1["status"] == "released"
      and s1["usable"] is True and s1["material_code"] == raw["code"] and s1["quantity"] == 300 and s1["warnings"] == [], r.text)
check("lower case, spaces and a trailing line break (as a scanner sends) still match",
      c.get("/api/scan", headers=WM, params={"code": f"  {R['batch_number'].lower()}\r\n"}).json()["id"] == R["id"])
check("the supplier's batch number also resolves when unique", c.get("/api/scan", headers=WM, params={"code": SB}).json()["id"] == R["id"])
check("unknown code -> 404", c.get("/api/scan", headers=WM, params={"code": "NOPE-123"}).status_code == 404)
check("empty code rejected", c.get("/api/scan", headers=WM, params={"code": ""}).status_code == 422)

# split: child resolves, and reports its parent
r = c.post("/api/distribution/transfers", headers=A, json={"batch_id": R["id"], "to_warehouse_id": W1, "quantity": 20, "reason": "label test"})
child = c.get("/api/scan", headers=A, params={"code": f"{R['batch_number']}-S1"}).json()
check("a split batch's label scans and points to its parent", r.status_code == 200 and child["parent_batch_number"] == R["batch_number"] and child["quantity"] == 20, child)
txt = pdf_text(c.get(f"/api/labels/batches?ids={child['id']}", headers=A).content)[1]
check("its label shows the batch it was split from", f"Split/rework of: {R['batch_number']}" in txt)

# current status beats the printed one
q = c.post("/api/materials", headers=A, json={"code": f"Q13{sfx}", "name": "second", "unit": "kg"}).json()
po2 = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": q["id"], "quantity": 5, "unit_price": 1}]}).json()
c.post(f"/api/purchase-orders/{po2['id']}/submit", headers=PROC)
c.post(f"/api/purchase-orders/{po2['id']}/approve", headers=A)
c.post("/api/goods-receipts", headers=A, json={"po_id": po2["id"], "warehouse_id": W0, "items": [
    {"po_item_id": po2["items"][0]["id"], "quantity": 5, "supplier_batch_no": f"SQ-{sfx}", "expiry_date": future(30)}]})
Q = c.get(f"/api/stock/batches?material_id={q['id']}", headers=A).json()[0]
sq = c.get("/api/scan", headers=WM, params={"code": Q["batch_number"]}).json()
check("a quarantined batch scans as NOT usable, with a warning", sq["status"] == "quarantine" and sq["usable"] is False
      and any("Quarantined" in w for w in sq["warnings"]), sq)
c.post(f"/api/stock/batches/{Q['id']}/status", headers=A, json={"status": "rejected", "reason": "failed"})
sq = c.get("/api/scan", headers=WM, params={"code": Q["batch_number"]}).json()
check("after rejection the same label now scans as REJECTED (current status wins over the printed one)", sq["status"] == "rejected"
      and sq["usable"] is False and any("REJECTED" in w for w in sq["warnings"]), sq)

# ---------------- Two finished batches (different expiry) for pick verification ----------------
print("--- dispatch pick verification")
f = c.post("/api/production/formulations", headers=PM, json={"product_id": fg["id"], "batch_size": 1000, "items": [{"material_id": raw["id"], "quantity": 100}]})
c.post(f"/api/production/formulations/{f.json()['id']}/approve", headers=A)


def produce(expiry_days):
    mo = c.post("/api/production/orders", headers=PM, json={"formulation_id": f.json()["id"], "planned_qty": 1000}).json()
    assert c.post(f"/api/production/orders/{mo['id']}/authorize", headers=A).status_code == 200
    c.post(f"/api/production/orders/{mo['id']}/start", headers=PM)
    for seq in range(1, 6):
        c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/start", headers=PM)
        c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/complete", headers=PM, json={})
    r = c.post(f"/api/production/orders/{mo['id']}/complete", headers=PM, json={
        "quantity_produced": 500, "mfg_date": date.today().isoformat(), "expiry_date": future(expiry_days), "warehouse_id": W0})
    assert r.status_code == 200, r.text
    bid = r.json()["output_batch_id"]
    c.post(f"/api/stock/batches/{bid}/status", headers=A, json={"status": "released", "reason": "ok"})
    return next(b for b in c.get(f"/api/stock/batches?material_id={fg['id']}", headers=A).json() if b["id"] == bid)


F1, F2 = produce(100), produce(200)
cust = c.post("/api/distribution/customers", headers=A, json={"code": f"C13{sfx}", "name": f"Cust {sfx}", "kind": "distributor"}).json()
new_dispatch = lambda qty: c.post("/api/distribution/dispatches", headers=A, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": qty}]}).json()
check("the label for a finished batch resolves too", c.get("/api/scan", headers=WM, params={"code": F1["batch_number"]}).json()["is_finished_product"] is True)

D1 = new_dispatch(10)
check("FEFO allocated the earlier-expiry batch", [i["batch"]["id"] for i in D1["items"]] == [F1["id"]] and D1["items"][0]["verified_at"] is None, D1)
vs = lambda did, code, h=WM: c.post(f"/api/distribution/dispatches/{did}/verify-scan", headers=h, json={"code": code})
check("needs dispatch:ship", vs(D1["id"], F1["batch_number"], PM).status_code == 403)
r = vs(D1["id"], F2["batch_number"])
check("scanning the WRONG batch (a later-expiry lot) is refused and says what to pick", r.status_code == 409 and "not allocated" in r.json()["detail"]
      and F1["batch_number"] in r.json()["detail"], r.text)
check("scanning garbage is refused", vs(D1["id"], "XYZ-NOT-A-BATCH").status_code == 409)
check("the wrong scans are in the audit trail", sum(1 for a in c.get("/api/audit-logs?entity=dispatch_order", headers=A).json()
                                                     if a["action"] == "scan_mismatch" and a["entity_id"] == str(D1["id"])) == 2)
r = vs(D1["id"], f" {F1['batch_number'].lower()} \n")
it = r.json()["items"][0]
check("scanning the right batch verifies the line (case / whitespace tolerant)", r.status_code == 200 and it["verified_at"] and it["verified_by"] == wm_id, r.text)
first = it["verified_at"]
check("scanning it again changes nothing (same time stamp, same user)",
      vs(D1["id"], F1["batch_number"]).json()["items"][0]["verified_at"][:19] == first[:19])
check("verification is audited", any(a["action"] == "scan_verify" and a["entity_id"] == str(D1["id"]) for a in c.get("/api/audit-logs?entity=dispatch_order", headers=A).json()))
check("a shipped order cannot be verified any more",
      c.post(f"/api/distribution/dispatches/{D1['id']}/dispatch", headers=WM).status_code == 200 and vs(D1["id"], F1["batch_number"]).status_code == 409)

print("--- 'scan before ship' policy")
st = c.get("/api/settings", headers=A).json()
check("the policy is off by default", st["require_scan_on_dispatch"] == 0, st)
D2 = new_dispatch(10)
check("with the policy off, shipping without scanning still works", c.post(f"/api/distribution/dispatches/{D2['id']}/dispatch", headers=WM).status_code == 200)
check("only 0 or 1 is accepted", c.put("/api/settings/require_scan_on_dispatch", headers=A, json={"value": 2}).status_code == 400)
check("needs setting:write", c.put("/api/settings/require_scan_on_dispatch", headers=WM, json={"value": 1}).status_code == 403)
check("admin switches the policy on", c.put("/api/settings/require_scan_on_dispatch", headers=A, json={"value": 1}).status_code == 200
      and c.get("/api/settings", headers=A).json()["require_scan_on_dispatch"] == 1)
D3 = new_dispatch(10)
r = c.post(f"/api/distribution/dispatches/{D3['id']}/dispatch", headers=WM)
check("shipping an unscanned order is now refused and names the batch", r.status_code == 409 and F1["batch_number"] in r.json()["detail"], r.text)
check("after scanning, it ships", vs(D3["id"], F1["batch_number"]).status_code == 200 and c.post(f"/api/distribution/dispatches/{D3['id']}/dispatch", headers=WM).status_code == 200)
c.put("/api/settings/require_scan_on_dispatch", headers=A, json={"value": 0})
check("policy switched off again", c.get("/api/settings", headers=A).json()["require_scan_on_dispatch"] == 0)

print("\nALL PHASE 13 CHECKS PASSED")
