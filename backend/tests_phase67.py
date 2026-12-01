"""End-to-end check of Phase 6 (traceability/recall) + Phase 7 (distribution/transfers).
Run from backend/ after `python seed.py`:   python tests_phase67.py
Builds a full chain: PO -> receipt -> release -> production -> finished batch -> dispatch -> recall trace.
"""
import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw):
    return {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": email, "password": pw}).json()["access_token"]}


A = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r["id"] for r in c.get("/api/roles", headers=A).json()}


def mkuser(tag, role):
    email = f"{tag}{sfx}@pharmaerp.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"T-{tag}{sfx}", "email": email, "full_name": f"{tag} {role}",
                                              "password": "Passw0rd!", "role_ids": [roles[role]]})
    assert r.status_code == 200, r.text
    return login(email, "Passw0rd!")


dm = mkuser("dm", "Distribution Manager")
wm = mkuser("wm", "Warehouse Manager")
pm = mkuser("pm", "Production Manager")
doc = mkuser("doc", "Documentation Officer")

mats = {m["code"]: m for m in c.get("/api/materials", headers=A).json()}
api_, exc, fg = mats["API-001"], mats["EXC-001"], mats["FG-001"]
sup = c.get("/api/suppliers", headers=A).json()[0]
wh = c.get("/api/warehouses", headers=A).json()[0]


def release(bid):
    r = c.post(f"/api/stock/batches/{bid}/status", headers=A, json={"status": "released"})
    assert r.status_code == 200, r.text


# ---- build the chain ----
po = c.post("/api/purchase-orders", headers=A, json={"supplier_id": sup["id"], "items": [
    {"material_id": api_["id"], "quantity": 100}, {"material_id": exc["id"], "quantity": 200}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=A)
c.post(f"/api/purchase-orders/{po['id']}/approve", headers=A)
FUT = str(date.today() + timedelta(days=700))
c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": wh["id"], "invoice_no": f"INV-{sfx}", "items": [
    {"po_item_id": po["items"][0]["id"], "quantity": 100, "supplier_batch_no": f"A-{sfx}", "expiry_date": FUT},
    {"po_item_id": po["items"][1]["id"], "quantity": 200, "supplier_batch_no": f"E-{sfx}", "expiry_date": FUT}]})
for b in c.get("/api/stock/batches", headers=A, params={"q": sfx}).json():
    release(b["id"])

fm = c.post("/api/production/formulations", headers=A, json={"product_id": fg["id"], "batch_size": 1000, "items": [
    {"material_id": api_["id"], "quantity": 10}, {"material_id": exc["id"], "quantity": 20}]}).json()
c.post(f"/api/production/formulations/{fm['id']}/approve", headers=A)
mo = c.post("/api/production/orders", headers=A, json={"formulation_id": fm["id"], "planned_qty": 500}).json()
mo = c.post(f"/api/production/orders/{mo['id']}/authorize", headers=A).json()
c.post(f"/api/production/orders/{mo['id']}/start", headers=A)
for seq in range(1, 6):
    c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/start", headers=A)
    c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/complete", headers=A, json={})

# make this run's finished batch the earliest-expiring so FEFO picks it
existing = [b["expiry_date"] for b in c.get("/api/stock/batches", headers=A, params={"material_id": fg["id"]}).json() if b["status"] == "released"]
exp = date.fromisoformat(min(existing)) - timedelta(days=1) if existing else date.today() + timedelta(days=300)
exp = max(exp, date.today() + timedelta(days=10))
r = c.post(f"/api/production/orders/{mo['id']}/complete", headers=A, json={
    "quantity_produced": 480, "quantity_rejected": 20, "mfg_date": str(date.today()), "expiry_date": str(exp), "warehouse_id": wh["id"]})
check("production completed", r.status_code == 200, r.text)
done = r.json()
OUT = done["output_batch_id"]
raw_ids = [a["batch"]["id"] for a in mo["allocations"]]
release(OUT)  # QC release override (full QC path is covered in tests_phase45.py)

# ---- Phase 6: traceability ----
t = c.get(f"/api/trace/batch/{OUT}", headers=pm).json()
check("finished batch traces to its manufacturing order", t["kind"] == "finished" and t["production"]["mo_number"] == done["mo_number"])
check("5 production stages in history", len(t["production"]["stages"]) == 5 and all(s["status"] == "done" for s in t["production"]["stages"]))
ins = t["production"]["inputs"]
check("traces back to raw material batches", {i["batch"]["material_code"] for i in ins} == {"API-001", "EXC-001"})
consumed = {i["batch"]["material_code"]: 0 for i in ins}
for i in ins:
    consumed[i["batch"]["material_code"]] += i["consumed_qty"]
check("consumed quantities match formulation", abs(consumed["API-001"] - 5) < 1e-6 and abs(consumed["EXC-001"] - 10) < 1e-6, str(consumed))
check("raw inputs trace to supplier / PO / GRN", all(i["receipt"] and i["receipt"]["po_number"] and i["receipt"]["grn_number"] for i in ins))
check("activity history has named people", len(t["people"]) >= 1 and all(isinstance(v, str) for v in t["people"].values()))

rb = c.get(f"/api/trace/batch/{raw_ids[0]}", headers=pm).json()
check("raw batch traces forward to this finished batch", rb["kind"] == "raw" and any(u["finished_batch"]["id"] == OUT for u in rb["used_in"]), str(rb["used_in"]))
check("recall lists affected finished batch", OUT in [x["id"] for x in rb["recall"]["affected_finished_batches"]])
check("no dispatches / customers for the new finished batch yet", t["dispatches"] == [] and t["recall"]["customers"] == [])
found = c.get("/api/trace/search", headers=pm, params={"q": f"A-{sfx}"}).json()
check("search by supplier batch number", len(found) == 1)
check("search by batch number", any(x["id"] == OUT for x in c.get("/api/trace/search", headers=pm, params={"q": t["batch"]["batch_number"]}).json()))
check("trace needs trace:read (403)", c.get(f"/api/trace/batch/{OUT}", headers=doc).status_code == 403)
check("trace needs auth (401)", c.get(f"/api/trace/batch/{OUT}").status_code == 401)
check("unknown batch 404", c.get("/api/trace/batch/9999999", headers=pm).status_code == 404)

# ---- Phase 7: customers & dispatch ----
cust = c.post("/api/distribution/customers", headers=dm, json={"code": f"C-{sfx}", "name": f"Test Distributor {sfx}"})
check("customer created", cust.status_code == 200, cust.text)
cust = cust.json()
check("duplicate customer code (409)", c.post("/api/distribution/customers", headers=dm, json={"code": f"C-{sfx}", "name": "x"}).status_code == 409)
check("warehouse manager cannot create dispatch (403)", c.post("/api/distribution/dispatches", headers=wm, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 1}]}).status_code == 403)
check("production manager cannot dispatch (403)", c.post("/api/distribution/dispatches", headers=pm, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 1}]}).status_code == 403)
check("raw material cannot be dispatched", c.post("/api/distribution/dispatches", headers=dm, json={"customer_id": cust["id"], "items": [{"material_id": api_["id"], "quantity": 1}]}).status_code == 400)
check("over-order blocked on shortage (409)", c.post("/api/distribution/dispatches", headers=dm, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 10_000_000}]}).status_code == 409)
check("min shelf-life filter blocks short-dated stock (409)", c.post("/api/distribution/dispatches", headers=dm, json={"customer_id": cust["id"], "min_days_to_expiry": 100000, "items": [{"material_id": fg["id"], "quantity": 1}]}).status_code == 409)

d = c.post("/api/distribution/dispatches", headers=dm, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 50}]})
check("dispatch allocated", d.status_code == 200 and d.json()["status"] == "allocated", d.text)
d = d.json()
check("FEFO allocated the earliest-expiring batch", d["items"][0]["batch"]["id"] == OUT and d["items"][0]["quantity"] == 50)
fs = {x["id"]: x for x in c.get("/api/distribution/finished-stock", headers=dm).json()}
check("allocation reserves stock", fs[OUT]["reserved"] == 50 and fs[OUT]["quantity"] == 480)
r = c.post("/api/distribution/transfers", headers=wm, json={"batch_id": OUT, "to_warehouse_id": wh["id"], "to_location_id": wh["locations"][-1]["id"]})
check("cannot transfer a batch with reservations (409)", r.status_code == 409, r.text)
check("cannot deliver before dispatch (409)", c.post(f"/api/distribution/dispatches/{d['id']}/deliver", headers=wm).status_code == 409)

d2 = c.post("/api/distribution/dispatches", headers=dm, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 20}]}).json()
check("cancel releases reservation", c.post(f"/api/distribution/dispatches/{d2['id']}/cancel", headers=dm).json()["status"] == "cancelled")
fs = {x["id"]: x for x in c.get("/api/distribution/finished-stock", headers=dm).json()}
check("reservation released after cancel", fs[OUT]["reserved"] == 50)

check("dispatch needs dispatch:ship (dm ok, doc 403)", c.post(f"/api/distribution/dispatches/{d['id']}/dispatch", headers=doc).status_code == 403)
r = c.post(f"/api/distribution/dispatches/{d['id']}/dispatch", headers=wm)
check("warehouse ships the order", r.status_code == 200 and r.json()["status"] == "dispatched", r.text)
check("cannot ship twice (409)", c.post(f"/api/distribution/dispatches/{d['id']}/dispatch", headers=wm).status_code == 409)
check("cannot cancel after shipping (409)", c.post(f"/api/distribution/dispatches/{d['id']}/cancel", headers=dm).status_code == 409)
stock = [b for b in c.get("/api/stock/batches", headers=A, params={"material_id": fg["id"]}).json() if b["id"] == OUT][0]
check("stock deducted on dispatch", stock["quantity"] == 430)
tx = c.get("/api/stock/transactions", headers=A, params={"batch_id": OUT}).json()
check("ledger issue references dispatch number", any(x["type"] == "issue" and x["reference"] == d["dispatch_number"] and x["quantity"] == -50 for x in tx))
check("delivered", c.post(f"/api/distribution/dispatches/{d['id']}/deliver", headers=wm).json()["status"] == "delivered")
check("dispatch history filter by customer", [x["id"] for x in c.get("/api/distribution/dispatches", headers=dm, params={"customer_id": cust["id"]}).json() if x["status"] == "delivered"] == [d["id"]])

# ---- recall now reaches the customer ----
rb = c.get(f"/api/trace/batch/{raw_ids[0]}", headers=pm).json()
cu = [x for x in rb["recall"]["customers"] if x["customer_code"] == f"C-{sfx}"]
check("raw-material recall reaches the customer", len(cu) == 1 and cu[0]["quantity"] == 50 and d["dispatch_number"] in cu[0]["dispatches"], str(rb["recall"]))
fr = c.get(f"/api/trace/batch/{OUT}", headers=pm).json()
check("finished-batch recall: dispatched 50, in stock 430", fr["recall"]["total_dispatched"] == 50 and fr["recall"]["total_in_stock"] == 430, str(fr["recall"]))

# ---- transfers ----
w2 = c.post("/api/warehouses", headers=A, json={"code": f"WT-{sfx}", "name": f"Transfer WH {sfx}"}).json()
loc = c.post(f"/api/warehouses/{w2['id']}/locations", headers=A, json={"code": "T1"}).json()
check("wrong-warehouse location rejected", c.post("/api/distribution/transfers", headers=wm, json={"batch_id": OUT, "to_warehouse_id": w2["id"], "to_location_id": wh["locations"][0]["id"]}).status_code == 400)
check("dm cannot transfer (no inventory:write)", c.post("/api/distribution/transfers", headers=dm, json={"batch_id": OUT, "to_warehouse_id": w2["id"]}).status_code == 403)
r = c.post("/api/distribution/transfers", headers=wm, json={"batch_id": OUT, "to_warehouse_id": w2["id"], "to_location_id": loc["id"], "reason": "Rebalancing"})
check("batch transferred", r.status_code == 200, r.text)
moved = [b for b in c.get("/api/stock/batches", headers=A, params={"material_id": fg["id"]}).json() if b["id"] == OUT][0]
check("batch now in destination warehouse/location", moved["warehouse_id"] == w2["id"] and moved["location_id"] == loc["id"] and moved["quantity"] == 430)
check("same-place transfer rejected", c.post("/api/distribution/transfers", headers=wm, json={"batch_id": OUT, "to_warehouse_id": w2["id"], "to_location_id": loc["id"]}).status_code == 400)
fr = c.get(f"/api/trace/batch/{OUT}", headers=pm).json()
check("transfer shows in batch history", len(fr["transfers"]) == 1 and any(x["type"] == "transfer" for x in fr["ledger"]))
check("movement activity trail recorded", len(fr["activity"]) >= 1)
check("transfers list", len(c.get("/api/distribution/transfers", headers=wm, params={"batch_id": OUT}).json()) == 1)
check("unauthenticated blocked", c.get("/api/distribution/dispatches").status_code == 401)
print("ALL PASSED")
