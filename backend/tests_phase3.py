"""End-to-end check of PO -> approval -> goods receipt -> release -> adjust -> alerts.
Run from backend/:  python tests_phase3.py   (uses the dev DB; creates test records)
"""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        raise SystemExit(1)


tok = c.post("/api/auth/login", data={"username": "admin@pharmaerp.com", "password": "Admin@123"}).json()["access_token"]
h = {"Authorization": "Bearer " + tok}
mats = c.get("/api/materials", headers=h).json()
sup = c.get("/api/suppliers", headers=h).json()[0]
wh = c.get("/api/warehouses", headers=h).json()[0]
m = mats[0]

po = c.post("/api/purchase-orders", headers=h, json={"supplier_id": sup["id"], "items": [
    {"material_id": m["id"], "quantity": 100, "unit_price": 5}]}).json()
check("PO created as draft with number", po["status"] == "draft" and po["po_number"].startswith("PO-"))
item = po["items"][0]

r = c.post("/api/goods-receipts", headers=h, json={"po_id": po["id"], "warehouse_id": wh["id"], "items": [
    {"po_item_id": item["id"], "quantity": 10, "expiry_date": str(date.today() + timedelta(days=400))}]})
check("cannot receive against unapproved PO (409)", r.status_code == 409)

check("submit ok", c.post(f"/api/purchase-orders/{po['id']}/submit", headers=h).json()["status"] == "pending_approval")
check("approve ok (superuser)", c.post(f"/api/purchase-orders/{po['id']}/approve", headers=h).json()["status"] == "approved")

exp = str(date.today() + timedelta(days=30))
avail0 = {x["material_id"]: x for x in c.get("/api/stock/summary", headers=h).json()}[m["id"]]["available"]
r = c.post("/api/goods-receipts", headers=h, json={"po_id": po["id"], "warehouse_id": wh["id"], "items": [
    {"po_item_id": item["id"], "quantity": 150, "expiry_date": exp}]})
check("over-receipt rejected (400)", r.status_code == 400)
r = c.post("/api/goods-receipts", headers=h, json={"po_id": po["id"], "warehouse_id": wh["id"], "items": [
    {"po_item_id": item["id"], "quantity": 10, "expiry_date": str(date.today() - timedelta(days=1))}]})
check("past expiry rejected (400)", r.status_code == 400)

r = c.post("/api/goods-receipts", headers=h, json={"po_id": po["id"], "warehouse_id": wh["id"], "invoice_no": "INV-1",
                                                    "items": [{"po_item_id": item["id"], "quantity": 60,
                                                               "supplier_batch_no": "SB-77", "expiry_date": exp}]})
check("partial receipt ok", r.status_code == 200 and r.json()["grn_number"].startswith("GRN-"))
check("PO now partially_received", c.get(f"/api/purchase-orders/{po['id']}", headers=h).json()["status"] == "partially_received")

batches = c.get("/api/stock/batches", headers=h, params={"q": "SB-77", "status": "quarantine"}).json()
b = batches[0]
check("batch created in quarantine with qty 60", b["status"] == "quarantine" and b["quantity"] == 60)

summ = {x["material_id"]: x for x in c.get("/api/stock/summary", headers=h).json()}[m["id"]]
check("quarantine stock not counted as available", summ["available"] == avail0 and summ["quarantine"] >= 60)

check("release ok", c.post(f"/api/stock/batches/{b['id']}/status", headers=h, json={"status": "released"}).json()["status"] == "released")
check("cannot re-change released batch (409)", c.post(f"/api/stock/batches/{b['id']}/status", headers=h, json={"status": "rejected"}).status_code == 409)

check("negative adjustment ok", c.post(f"/api/stock/batches/{b['id']}/adjust", headers=h, json={"quantity_change": -5, "reason": "Sampling loss"}).json()["quantity"] == 55)
check("adjustment below zero rejected", c.post(f"/api/stock/batches/{b['id']}/adjust", headers=h, json={"quantity_change": -999, "reason": "oops"}).status_code == 400)

alerts = c.get("/api/stock/alerts", headers=h, params={"days": 60}).json()
check("batch appears in near-expiry alerts", any(a["batch_id"] == b["id"] for a in alerts["near_expiry"]))

tx = c.get("/api/stock/transactions", headers=h, params={"batch_id": b["id"]}).json()
check("ledger has receipt + status_change + adjustment", {t["type"] for t in tx} == {"receipt", "status_change", "adjustment"})

check("unauthenticated blocked", c.get("/api/purchase-orders").status_code == 401)
print("ALL PASSED")
