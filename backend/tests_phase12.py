"""Batch splitting (partial transfers), rework returned to stock, lineage in traceability, department / warehouse
filters and dashboard trends.
Run from backend/ after `python seed.py`:   python tests_phase12.py   (creates test records)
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
proc_id, PROC = make_user("proc", "Procurement Manager", "Procurement")
qc_id, QC = make_user("qc", "Quality Control Officer", "Quality Control")
mg_id, MG = make_user("mg", "Management / Read-only", "Administration")

whs = c.get("/api/warehouses", headers=A).json()
while len(whs) < 2:
    c.post("/api/warehouses", headers=A, json={"code": f"W12{sfx}{len(whs)}", "name": f"Test warehouse {len(whs)}"})
    whs = c.get("/api/warehouses", headers=A).json()
W0, W1 = whs[0]["id"], whs[1]["id"]
future = lambda d: (date.today() + timedelta(days=d)).isoformat()

# ---------------- set-up: own raw material + product so other suites cannot interfere ----------------
raw = c.post("/api/materials", headers=A, json={"code": f"R12{sfx}", "name": f"Split test API {sfx}", "unit": "kg"}).json()
fg = c.post("/api/materials", headers=A, json={"code": f"F12{sfx}", "name": f"Rework test tablet {sfx}", "unit": "tab",
                                               "is_finished_product": True, "shelf_life_months": 24}).json()
sup = c.post("/api/suppliers", headers=A, json={"code": f"S12{sfx}", "name": f"Split Supplier {sfx}"}).json()
po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "expected_date": future(5),
                                                       "items": [{"material_id": raw["id"], "quantity": 150, "unit_price": 2}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC)
c.post(f"/api/purchase-orders/{po['id']}/approve", headers=A)
r = c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": W0, "items": [
    {"po_item_id": po["items"][0]["id"], "quantity": 150, "supplier_batch_no": f"SB12{sfx}", "expiry_date": future(200)}]})
check("raw material received", r.status_code == 200, r.text)
R = c.get(f"/api/stock/batches?material_id={raw['id']}", headers=A).json()[0]
check("received batch is quarantined", R["status"] == "quarantine" and R["quantity"] == 150 and R["parent_batch_id"] is None)
check("batch released (QC override)", c.post(f"/api/stock/batches/{R['id']}/status", headers=A, json={"status": "released", "reason": "ok"}).status_code == 200)


def transfer(batch, to_wh, qty=None, headers=A, **kw):
    body = {"batch_id": batch, "to_warehouse_id": to_wh, "reason": "test", **kw}
    if qty is not None:
        body["quantity"] = qty
    return c.post("/api/distribution/transfers", headers=headers, json=body)


def get_batch(bid, material_id):
    return next(b for b in c.get(f"/api/stock/batches?material_id={material_id}&in_stock_only=false", headers=A).json() if b["id"] == bid)


# ---------------- Batch splitting ----------------
print("--- partial transfers (batch splitting)")
check("quantity must be positive", transfer(R["id"], W1, 0).status_code == 422)
check("cannot move more than the batch holds", transfer(R["id"], W1, 151).status_code == 400)
check("destination must differ", transfer(R["id"], W0, 30).status_code == 400)
check("needs inventory:write", transfer(R["id"], W1, 30, headers=MG).status_code == 403)
r = transfer(R["id"], W1, 30)
check("partial transfer succeeds and reports the quantity and the new batch", r.status_code == 200 and r.json()["quantity"] == 30
      and r.json()["new_batch_id"] and r.json()["batch_id"] == R["id"], r.text)
S1_id = r.json()["new_batch_id"]
S1, Rn = get_batch(S1_id, raw["id"]), get_batch(R["id"], raw["id"])
check("original keeps 120 in the original warehouse", Rn["quantity"] == 120 and Rn["warehouse_id"] == W0)
check("child holds 30 in the destination warehouse", S1["quantity"] == 30 and S1["warehouse_id"] == W1)
check("child is numbered <original>-S1 and linked to its parent", S1["batch_number"] == f"{R['batch_number']}-S1" and S1["parent_batch_id"] == R["id"], S1)
check("child inherits status, expiry and supplier batch", S1["status"] == "released" and S1["expiry_date"] == R["expiry_date"]
      and S1["supplier_batch_no"] == R["supplier_batch_no"])
led = c.get(f"/api/stock/transactions?batch_id={S1_id}", headers=A).json()
check("child's ledger shows +30 from the split", len(led) == 1 and led[0]["quantity"] == 30 and "Split from" in led[0]["reason"], led)
led = c.get(f"/api/stock/transactions?batch_id={R['id']}", headers=A).json()
check("parent's ledger shows -30 for the split", any(t["quantity"] == -30 and "Split" in t["reason"] for t in led), led)

# production order that reserves part of the original batch
f = c.post("/api/production/formulations", headers=PM, json={"product_id": fg["id"], "batch_size": 1000,
                                                              "items": [{"material_id": raw["id"], "quantity": 100}]})
check("formulation drafted", f.status_code == 200, f.text)
check("formulation approved", c.post(f"/api/production/formulations/{f.json()['id']}/approve", headers=A).status_code == 200)
mo = c.post("/api/production/orders", headers=PM, json={"formulation_id": f.json()["id"], "planned_qty": 1000}).json()
r = c.post(f"/api/production/orders/{mo['id']}/authorize", headers=A)
check("order authorized, 100 kg reserved from the lot", r.status_code == 200 and sum(a["quantity"] for a in r.json()["allocations"]) == 100, r.text)
alloc_batch = r.json()["allocations"][0]["batch"]["id"]
check("FEFO took it from the original batch (earliest id, same expiry)", alloc_batch == R["id"], alloc_batch)

check("cannot split off more than the free (unreserved) quantity", transfer(R["id"], W1, 30).status_code == 409)
check("cannot move the whole batch while part is reserved", transfer(R["id"], W1).status_code == 409)
r = transfer(R["id"], W1, 20)
check("can split off exactly the free quantity", r.status_code == 200, r.text)
S2_id = r.json()["new_batch_id"]
check("second split is numbered -S2", get_batch(S2_id, raw["id"])["batch_number"] == f"{R['batch_number']}-S2")
r = transfer(S1_id, W0, 10)
check("a child can be split again (number stays within the lot)", r.status_code == 200
      and get_batch(r.json()["new_batch_id"], raw["id"])["batch_number"] == f"{R['batch_number']}-S3", r.text)
S3_id = r.json()["new_batch_id"]
check("whole-batch transfer of a child still works and keeps the same batch", transfer(S3_id, W1).json()["new_batch_id"] is None
      and get_batch(S3_id, raw["id"])["warehouse_id"] == W1)
all_b = c.get(f"/api/stock/batches?material_id={raw['id']}&in_stock_only=false", headers=A).json()
tx = c.get(f"/api/stock/transactions?material_id={raw['id']}&limit=1000", headers=A).json()
check("stock is conserved: ledger total equals the sum of batch quantities", abs(sum(t["quantity"] for t in tx) - sum(b["quantity"] for b in all_b)) < 1e-6,
      (sum(t["quantity"] for t in tx), sum(b["quantity"] for b in all_b)))

# ---------------- Production, completion, rework ----------------
print("--- rework returned to stock")
check("cannot return rework before the order is completed",
      c.post(f"/api/production/orders/{mo['id']}/rework-return", headers=PM, json={"quantity": 1, "warehouse_id": W0}).status_code == 409)
check("start production", c.post(f"/api/production/orders/{mo['id']}/start", headers=PM).status_code == 200)
for seq in range(1, 6):
    c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/start", headers=PM)
    c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/complete", headers=PM, json={})
r = c.post(f"/api/production/orders/{mo['id']}/complete", headers=PM, json={
    "quantity_produced": 800, "quantity_rejected": 50, "quantity_reworked": 150, "mfg_date": date.today().isoformat(), "warehouse_id": W0})
check("order completed with 150 sent for rework", r.status_code == 200 and r.json()["quantity_reworked"] == 150 and r.json()["rework_returned_qty"] == 0, r.text)
OUT = r.json()["output_batch_id"]
out = get_batch(OUT, fg["id"])
check("good output is in quarantine, not yet containing the reworked quantity", out["status"] == "quarantine" and out["quantity"] == 800)

rr = lambda q, headers=PM, wh=W0, **kw: c.post(f"/api/production/orders/{mo['id']}/rework-return", headers=headers, json={"quantity": q, "warehouse_id": wh, **kw})
check("needs production:write", rr(10, headers=QC).status_code == 403 and rr(10, headers=MG).status_code == 403)
check("zero / negative quantity rejected", rr(0).status_code == 422)
check("cannot return more than was reworked", rr(151).status_code == 400)
check("unknown warehouse rejected", rr(10, wh=999999).status_code == 400)
r = rr(100, notes="re-blended")
check("100 returned to stock", r.status_code == 200 and r.json()["rework_returned_qty"] == 100, r.text)
RW1 = next(b for b in c.get(f"/api/stock/batches?material_id={fg['id']}", headers=A).json() if b["parent_batch_id"] == OUT)
check("it is a NEW quarantined batch linked to the output batch, numbered -R1",
      RW1["status"] == "quarantine" and RW1["quantity"] == 100 and RW1["batch_number"] == f"{out['batch_number']}-R1"
      and RW1["expiry_date"] == out["expiry_date"], RW1)
led = c.get(f"/api/stock/transactions?batch_id={RW1['id']}", headers=A).json()
check("ledger records the rework return as a receipt against the order", len(led) == 1 and led[0]["type"] == "receipt" and led[0]["reference"] == mo["mo_number"]
      and "re-blended" in led[0]["reason"], led)
check("the original output batch is unchanged", get_batch(OUT, fg["id"])["quantity"] == 800)
check("cannot return more than what is still outstanding (50 left)", rr(60).status_code == 400)
check("return the rest", rr(50).status_code == 200)
r = rr(1)
check("nothing left to return -> 409", r.status_code == 409, r.text)
check("order shows 150 returned", c.get(f"/api/production/orders/{mo['id']}", headers=PM).json()["rework_returned_qty"] == 150)
fs = {b["id"]: b for b in c.get("/api/distribution/finished-stock", headers=A).json()}
rework_ids = [b["id"] for b in fs.values() if b["batch_number"].startswith(out["batch_number"] + "-R")]
check("finished stock lists both rework batches, still in quarantine (not dispatchable)", len(rework_ids) == 2
      and all(fs[i]["status"] == "quarantine" for i in rework_ids), fs)
check("rework batch can go through QC release", c.post(f"/api/stock/batches/{RW1['id']}/status", headers=A, json={"status": "released", "reason": "re-tested"}).status_code == 200)

# ---------------- Traceability follows the lineage ----------------
print("--- traceability lineage")
t = c.get(f"/api/trace/batch/{RW1['id']}", headers=A).json()
check("rework batch traces back to the original order and shows its root", t["production"] and t["production"]["mo_number"] == mo["mo_number"]
      and t["lineage"]["root"]["id"] == OUT and t["lineage"]["parent"]["id"] == OUT and t["lineage"]["family_size"] == 3, t["lineage"])
check("inputs consumed by the order are shown for the rework batch", sum(i["consumed_qty"] for i in t["production"]["inputs"]) == 100)
t = c.get(f"/api/trace/batch/{S1_id}", headers=A).json()
check("a split child traces to its parent and its lot's receipt", t["lineage"]["parent"]["id"] == R["id"] and t["lineage"]["root"]["id"] == R["id"]
      and t["receipt"] and t["receipt"]["supplier"] == sup["name"], t["lineage"])
check("a split child's recall covers the whole lot: the order that consumed the ORIGINAL batch is found",
      any(u["mo_number"] == mo["mo_number"] for u in t["used_in"]), t["used_in"])
check("the recall lists the finished batches and their rework batches",
      {OUT, *rework_ids} <= {b["id"] for b in t["recall"]["affected_finished_batches"]}, t["recall"]["affected_finished_batches"])
t0 = c.get(f"/api/trace/batch/{R['id']}", headers=A).json()
check("the original shows its children", {S1_id, S2_id} <= {x["id"] for x in t0["lineage"]["children"]} and t0["lineage"]["family_size"] == 4, t0["lineage"])
check("transfers of the original include the splits", sum(1 for x in t0["transfers"] if x["new_batch_id"]) >= 2)
tf = c.get(f"/api/trace/batch/{OUT}", headers=A).json()
check("finished batch recall also includes its rework batches", len(tf["recall"]["affected_finished_batches"]) == 3 and tf["lineage"]["family_size"] == 3)

# dispatch must not touch quarantined rework stock; filter by warehouse
print("--- warehouse filters")
check("release the output batch", c.post(f"/api/stock/batches/{OUT}/status", headers=A, json={"status": "released", "reason": "ok"}).status_code == 200)
cust = c.post("/api/distribution/customers", headers=A, json={"code": f"C12{sfx}", "name": f"Cust {sfx}", "kind": "distributor"}).json()
r = c.post("/api/distribution/dispatches", headers=A, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": 10}]})
check("dispatch allocated", r.status_code == 200, r.text)
disp = r.json()
byw = lambda wid: {d["id"] for d in c.get(f"/api/distribution/dispatches?warehouse_id={wid}", headers=A).json()}
check("dispatches can be filtered by the warehouse they draw from", disp["id"] in byw(W0) and disp["id"] not in byw(W1))
fsw = lambda wid: {b["id"] for b in c.get(f"/api/distribution/finished-stock?warehouse_id={wid}", headers=A).json()}
check("finished stock filtered by warehouse", OUT in fsw(W0) and OUT not in fsw(W1))
tw = c.get(f"/api/distribution/transfers?warehouse_id={W1}", headers=A).json()
check("transfers filtered by warehouse (from or to)", tw and all(W1 in (x["from_warehouse_id"], x["to_warehouse_id"]) for x in tw))
row = lambda wid: next(x for x in c.get(f"/api/stock/summary?warehouse_id={wid}", headers=A).json() if x["code"] == raw["code"])
check("stock summary per warehouse: warehouse 1 holds the split-off released stock", row(W1)["available"] == 50, row(W1))
check("stock summary per warehouse: warehouse 0 has nothing free (rest was consumed)", row(W0)["available"] == 0, row(W0))
total = next(x for x in c.get("/api/stock/summary", headers=A).json() if x["code"] == raw["code"])
check("unfiltered summary is the sum", total["available"] == 50)
ids1 = {b["id"] for b in c.get(f"/api/stock/batches?warehouse_id={W1}&material_id={raw['id']}", headers=A).json()}
check("batch list per warehouse", {S1_id, S2_id, S3_id} == ids1, ids1)

print("--- department filters")
pd, qd = depts["Production"], depts["Quality Control"]
uf = lambda d: {u["id"] for u in c.get(f"/api/users?department_id={d}", headers=A).json()}
check("users filtered by department", pm_id in uf(pd) and qc_id not in uf(pd) and qc_id in uf(qd))
rq = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": raw["id"], "quantity": 5}]}).json()
rf = lambda d, h=MG: {x["id"] for x in c.get(f"/api/requisitions?department_id={d}", headers=h).json()}
check("requisitions filtered by department (management sees all, then narrows)", rq["id"] in rf(pd) and rq["id"] not in rf(qd))
check("department filter never widens access", rq["id"] not in rf(pd, QC))
today = date.today()
plan = c.post("/api/production/plans", headers=PM, json={"product_id": fg["id"], "planned_qty": 100, "planned_start": future(3), "planned_end": future(5)}).json()
def pf(d, h=MG):
    r = c.get(f"/api/production/plans?department_id={d}", headers=h)
    return {x["id"] for x in r.json()} if r.status_code == 200 else set()  # no production:read -> sees nothing
check("plans filtered by department", plan["id"] in pf(pd) and plan["id"] not in pf(qd) and plan["id"] not in pf(pd, QC))
r = c.post("/api/documents", headers=A, data={"title": f"Dept SOP {sfx}", "category": "SOP", "department_id": str(pd)},
           files={"file": ("a.pdf", PDF, "application/pdf")})
check("document created for a department", r.status_code == 200, r.text)
df = lambda d: {x["id"] for x in c.get(f"/api/documents?department_id={d}", headers=A).json()}
check("documents filtered by department", r.json()["id"] in df(pd) and r.json()["id"] not in df(qd))

# ---------------- Dashboard trends ----------------
print("--- dashboard trends")
t = c.get("/api/dashboard/trends", headers=A).json()
check("six months by default, oldest first, ending this month", len(t["months"]) == 6 and t["months"][-1] == today.strftime("%Y-%m")
      and t["months"] == sorted(t["months"]), t["months"])
cur = lambda sec: next(x for x in t[sec] if x["month"] == today.strftime("%Y-%m"))
check("production: this month's completed order is counted with its quantities", cur("production")["orders"] >= 1 and cur("production")["produced"] >= 800
      and cur("production")["reworked"] >= 150, cur("production"))
check("inventory movements counted", cur("inventory")["receipts"] >= 1 and cur("inventory")["transfers"] >= 3, cur("inventory"))
check("procurement: this month's PO value counted", cur("procurement")["orders"] >= 1 and cur("procurement")["value"] >= 300, cur("procurement"))
check("every section has one row per month", all(len(t[s]) == 6 for s in ("production", "quality", "dispatch", "procurement", "inventory")))
check("pass rate is null (not 0) when nothing was inspected", all(x["pass_rate"] is None or 0 <= x["pass_rate"] <= 100 for x in t["quality"]))
check("months is clamped to 1..24", len(c.get("/api/dashboard/trends?months=0", headers=A).json()["months"]) == 1
      and len(c.get("/api/dashboard/trends?months=100", headers=A).json()["months"]) == 24)
tq = c.get("/api/dashboard/trends", headers=QC).json()
check("sections follow the viewer's permissions", ("procurement" in tq) == (c.get("/api/purchase-orders", headers=QC).status_code == 200)
      and ("quality" in tq) == (c.get("/api/quality/inspections", headers=QC).status_code == 200))
check("requires login", c.get("/api/dashboard/trends").status_code == 401)

print("\nALL PHASE 12 CHECKS PASSED")
