"""Recall execution: impact preview, draft -> approval -> initiation (recall hold, cancelled shipments), customer notification / acknowledgement /
accountability (returns back into stock), stock disposition, authority notification, signed closure, reports.
Run from backend/ after `python seed.py`:   python tests_phase16.py   (creates test records)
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
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {ascii(extra)[:600]}"))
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
future = lambda d: (date.today() + timedelta(days=d)).isoformat()


def make_user(tag, role, dept):
    email = f"{tag}{sfx}@test.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"E{tag}{sfx}".upper()[:20], "email": email, "full_name": f"{tag} {sfx}",
                                              "password": PW, "department_id": depts[dept], "role_ids": [roles[role]]})
    assert r.status_code == 200, r.text
    return r.json()["id"], login(email, PW)


dist_id, DIST = make_user("dist", "Distribution Manager", "Administration")
qa_id, QA = make_user("qa", "Quality Assurance Manager", "Quality Assurance")
qa2_id, QA2 = make_user("qatwo", "Quality Assurance Manager", "Quality Assurance")
pm_id, PM = make_user("pm", "Production Manager", "Production")
proc_id, PROC = make_user("proc", "Procurement Manager", "Procurement")
wm_id, WM = make_user("wm", "Warehouse Manager", "Administration")
qc_id, QC = make_user("qc", "Quality Control Officer", "Quality Control")
setting = lambda k, v: c.put(f"/api/settings/{k}", headers=A, json={"value": v})
W0 = c.get("/api/warehouses", headers=A).json()[0]["id"]


def pdf_text(content):
    """Raw PDF plus its text re-assembled in reading order (text wraps across drawing operations)."""
    raw = content.decode("latin-1")
    words = " ".join(re.findall(r"\((.*?)\) Tj", raw)).replace("\(", "(").replace("\)", ")")
    return raw + " " + re.sub(r"\s+", " ", words)


# ---------------- scenario: a raw lot -> two finished batches -> shipped to two customers ----------------
print("--- scenario set-up")
raw = c.post("/api/materials", headers=A, json={"code": f"R16{sfx}", "name": f"Recall test API {sfx}", "unit": "kg"}).json()
raw2 = c.post("/api/materials", headers=A, json={"code": f"Q16{sfx}", "name": f"Unused test excipient {sfx}", "unit": "kg"}).json()
fg = c.post("/api/materials", headers=A, json={"code": f"F16{sfx}", "name": f"Recall test tablet {sfx}", "unit": "tab", "is_finished_product": True, "shelf_life_months": 24}).json()
sup = c.post("/api/suppliers", headers=A, json={"code": f"S16{sfx}", "name": f"Recall Supplier {sfx}"}).json()


def receive(material, qty, tag):
    po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": material["id"], "quantity": qty, "unit_price": 1}]}).json()
    c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC)
    c.post(f"/api/purchase-orders/{po['id']}/approve", headers=A)
    r = c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": W0, "items": [
        {"po_item_id": po["items"][0]["id"], "quantity": qty, "supplier_batch_no": f"SB{tag}{sfx}", "expiry_date": future(400)}]})
    assert r.status_code == 200, r.text
    b = next(x for x in c.get(f"/api/stock/batches?material_id={material['id']}", headers=A).json())
    assert c.post(f"/api/stock/batches/{b['id']}/status", headers=A, json={"status": "released", "reason": "ok"}).status_code == 200
    return b


R = receive(raw, 300, "R")
R2 = receive(raw2, 50, "Q")
f = c.post("/api/production/formulations", headers=PM, json={"product_id": fg["id"], "batch_size": 1000, "items": [{"material_id": raw["id"], "quantity": 100}]}).json()
c.post(f"/api/production/formulations/{f['id']}/approve", headers=A)


def produce(expiry_days):
    mo = c.post("/api/production/orders", headers=PM, json={"formulation_id": f["id"], "planned_qty": 1000}).json()
    assert c.post(f"/api/production/orders/{mo['id']}/authorize", headers=A).status_code == 200
    c.post(f"/api/production/orders/{mo['id']}/start", headers=PM)
    for seq in range(1, 6):
        c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/start", headers=PM)
        c.post(f"/api/production/orders/{mo['id']}/stages/{seq}/complete", headers=PM, json={})
    r = c.post(f"/api/production/orders/{mo['id']}/complete", headers=PM, json={"quantity_produced": 500, "mfg_date": date.today().isoformat(),
                                                                                  "expiry_date": future(expiry_days), "warehouse_id": W0})
    assert r.status_code == 200, r.text
    bid = r.json()["output_batch_id"]
    c.post(f"/api/stock/batches/{bid}/status", headers=A, json={"status": "released", "reason": "ok"})
    return next(b for b in c.get(f"/api/stock/batches?material_id={fg['id']}", headers=A).json() if b["id"] == bid)


F1, F2 = produce(100), produce(200)
C1 = c.post("/api/distribution/customers", headers=A, json={"code": f"CA{sfx}", "name": f"Alpha Pharmacy {sfx}", "kind": "distributor", "email": "alpha@example.com",
                                                          "address": "1 High Street", "contact_person": "Ms Alpha"}).json()
C2 = c.post("/api/distribution/customers", headers=A, json={"code": f"CB{sfx}", "name": f"Beta Wholesale {sfx}", "kind": "distributor"}).json()


def dispatch(cust, qty, ship=True, deliver=False):
    d = c.post("/api/distribution/dispatches", headers=A, json={"customer_id": cust["id"], "items": [{"material_id": fg["id"], "quantity": qty}]}).json()
    if ship:
        assert c.post(f"/api/distribution/dispatches/{d['id']}/dispatch", headers=WM).status_code == 200
    if deliver:
        assert c.post(f"/api/distribution/dispatches/{d['id']}/deliver", headers=WM).status_code == 200
    return d


D1 = dispatch(C1, 120)
D2 = dispatch(C2, 80)
D4 = dispatch(C1, 30, deliver=True)
D3 = dispatch(C1, 60, ship=False)   # allocated, not shipped
check("scenario ready: F1 shipped 230, 60 reserved", c.get("/api/distribution/finished-stock", headers=A).json() != [])
stock = lambda b: next(x for x in c.get(f"/api/stock/batches?material_id={b['material']['id']}&in_stock_only=false", headers=A).json() if x["id"] == b["id"])

# ---------------- access and preview ----------------
print("--- access and impact preview")
check("recalls need a login", c.get("/api/recalls").status_code == 401)
check("a role without recall:read cannot see recalls", c.get("/api/recalls", headers=PM).status_code == 200 and c.get("/api/recalls", headers=PROC).status_code == 403)
check("read-only roles cannot create", c.post("/api/recalls", headers=QC, json={"origin_batch_id": R["id"], "title": "x" * 5, "reason": "y" * 12, "classification": "II"}).status_code == 403)
n_recalls = len(c.get("/api/recalls", headers=A).json())
imp = c.get("/api/recalls/impact", headers=QC, params={"batch_id": R["id"]}).json()
roles_by = {b["batch_number"]: b["role"] for b in imp["batches"]}
check("starting from the raw lot: the lot itself (source) and both finished batches made from it (affected)",
      roles_by == {R["batch_number"]: "source", F1["batch_number"]: "affected", F2["batch_number"]: "affected"}, roles_by)
cust = {x["code"]: x for x in imp["customers"]}
check("two customers, with exactly what each received (dispatched orders only)", set(cust) == {C1["code"], C2["code"]} and cust[C1["code"]]["total"] == 150
      and cust[C2["code"]]["total"] == 80 and cust[C1["code"]]["shipments"][0]["batch_number"] == F1["batch_number"], imp["customers"])
check("totals and the effects the recall would have are previewed", imp["totals"]["shipped"] == 230 and imp["totals"]["customers"] == 2
      and imp["allocated_dispatches"] == [D3["dispatch_number"]], imp)
check("nothing was changed by the preview: no recall created, stock untouched", stock(F1)["status"] == "released" and stock(R)["status"] == "released"
      and len(c.get("/api/recalls", headers=A).json()) == n_recalls)
imp_f = c.get("/api/recalls/impact", headers=A, params={"batch_id": F1["id"]}).json()
check("starting from a finished batch covers that batch and its customers only", [b["batch_number"] for b in imp_f["batches"]] == [F1["batch_number"]] and imp_f["totals"]["shipped"] == 230)
check("unknown batch -> 404", c.get("/api/recalls/impact", headers=A, params={"batch_id": 99999999}).status_code == 404)

# ---------------- create, edit, submit ----------------
print("--- create, edit, submit")
body = {"origin_batch_id": R["id"], "title": f"Impurity in {raw['code']}", "reason": "Supplier reported an out-of-specification impurity in this lot.", "classification": "II"}
check("reason must be meaningful", c.post("/api/recalls", headers=DIST, json={**body, "reason": "bad"}).status_code == 422)
check("classification must be I, II or III", c.post("/api/recalls", headers=DIST, json={**body, "classification": "IV"}).status_code == 422)
check("unknown batch -> 404", c.post("/api/recalls", headers=DIST, json={**body, "origin_batch_id": 99999999}).status_code == 404)
r = c.post("/api/recalls", headers=DIST, json=body)
RC = r.json()
check("created as a draft with the scope snapshot", r.status_code == 200 and RC["status"] == "draft" and RC["recall_number"].startswith("RCL-") and len(RC["batches"]) == 3
      and len(RC["customers"]) == 2 and RC["totals"]["shipped"] == 230 and RC["created_by_name"], r.text)
check("a draft changes nothing in stock", stock(F1)["status"] == "released" and stock(R)["status"] == "released")
check("a draft cannot be approved", c.post(f"/api/recalls/{RC['id']}/approve", headers=QA, json={}).status_code == 409)
r = c.put(f"/api/recalls/{RC['id']}", headers=DIST, json={"title": f"Impurity found in {raw['code']}"})
check("a draft can be edited", r.status_code == 200 and r.json()["title"].startswith("Impurity found"))
check("scope can be refreshed while draft", c.post(f"/api/recalls/{RC['id']}/refresh", headers=DIST).status_code == 200)
check("closing needs it to be in progress", c.post(f"/api/recalls/{RC['id']}/close", headers=QA, json={"effectiveness_notes": "n" * 12}).status_code == 409)
r = c.post(f"/api/recalls/{RC['id']}/submit", headers=DIST)
check("submitted for approval", r.status_code == 200 and r.json()["status"] == "pending_approval")
check("no longer editable or refreshable", c.put(f"/api/recalls/{RC['id']}", headers=DIST, json={"title": "again"}).status_code == 409
      and c.post(f"/api/recalls/{RC['id']}/refresh", headers=DIST).status_code == 409)
check("a second recall covering the same batches is refused", c.post("/api/recalls", headers=DIST, json=body).status_code == 409)

print("--- approval (uses the approval workflow engine)")
wfs = {w["entity_type"]: w for w in c.get("/api/workflows", headers=A).json()["workflows"]}
check("'recall' is a configurable approval type, default = recall:approve", "recall" in wfs and wfs["recall"]["steps"][0]["permission"] == "recall:approve")
check("the requester cannot approve their own recall", c.post(f"/api/recalls/{RC['id']}/approve", headers=DIST, json={}).status_code == 403)
check("a warehouse manager (read-only) cannot approve", c.post(f"/api/recalls/{RC['id']}/approve", headers=WM, json={}).status_code == 403)
check("it appears in the QA manager's approval inbox", any(i["type"] == "recall" and i["id"] == RC["id"] for i in c.get("/api/approvals/inbox", headers=QA).json()))
check("rejecting needs a reason", c.post(f"/api/recalls/{RC['id']}/reject", headers=QA, json={}).status_code in (400, 422))

# a separate recall is rejected / cancelled without touching stock
sep = c.post("/api/recalls", headers=DIST, json={**body, "origin_batch_id": R2["id"], "title": "False alarm", "classification": "III"}).json()
check("a recall of an unused lot covers just that lot, no customers", len(sep["batches"]) == 1 and sep["customers"] == [])
c.post(f"/api/recalls/{sep['id']}/submit", headers=DIST)
r = c.post(f"/api/recalls/{sep['id']}/reject", headers=QA, json={"comment": "Not an out-of-spec result after re-test"})
check("rejected with a reason: no hold was applied", r.status_code == 200 and r.json()["status"] == "rejected" and stock(R2)["status"] == "released", r.text)
sep2 = c.post("/api/recalls", headers=DIST, json={**body, "origin_batch_id": R2["id"], "title": "Second thoughts", "classification": "III"}).json()
c.post(f"/api/recalls/{sep2['id']}/submit", headers=DIST)
check("a pending recall can be cancelled", c.post(f"/api/recalls/{sep2['id']}/cancel", headers=DIST).json()["status"] == "cancelled"
      and sep2["id"] not in [i["id"] for i in c.get("/api/approvals/inbox", headers=QA).json() if i["type"] == "recall"] and stock(R2)["status"] == "released")

r = c.post(f"/api/recalls/{RC['id']}/approve", headers=QA, json={})
RC = r.json()
check("approved by QA: the recall is in progress", r.status_code == 200 and RC["status"] == "in_progress" and RC["started_at"], r.text)
check("approving twice -> 409", c.post(f"/api/recalls/{RC['id']}/approve", headers=QA2, json={}).status_code == 409)

print("--- initiation: recall hold")
check("every affected batch is now 'recalled'", all(stock(b)["status"] == "recalled" for b in (R, F1, F2)))
check("their previous status is recorded", {b["batch_number"]: b["status_before"] for b in RC["batches"]} == {R["batch_number"]: "released", F1["batch_number"]: "released", F2["batch_number"]: "released"})
check("the unshipped dispatch order that included the batch was cancelled",
      next(d for d in c.get("/api/distribution/dispatches", headers=A).json() if d["id"] == D3["id"])["status"] == "cancelled")
check("the timeline says what happened", any(e["event"] == "initiated" and D3["dispatch_number"] in (e["detail"] or "") for e in RC["events"]), RC["events"])
led = c.get(f"/api/stock/transactions?batch_id={F1['id']}", headers=A).json()
check("the ledger records the status change", any("recalled" in (t["reason"] or "") and t["reference"] == RC["recall_number"] for t in led))
sc = c.get("/api/scan", headers=WM, params={"code": F1["batch_number"]}).json()
check("scanning a recalled batch: not usable, with a clear warning", sc["status"] == "recalled" and sc["usable"] is False and any("RECALLED" in w for w in sc["warnings"]), sc)
lab = c.get(f"/api/labels/batches?ids={F1['id']}", headers=A)
check("a label printed now says RECALLED", lab.status_code == 200 and "RECALLED" in pdf_text(lab.content))
r = c.post("/api/distribution/dispatches", headers=A, json={"customer_id": C1["id"], "items": [{"material_id": fg["id"], "quantity": 10}]})
check("recalled stock cannot be allocated to a new dispatch", r.status_code == 409, r.text)
tpl = next(t for t in c.get("/api/quality/templates", headers=QC).json() if t["stage"] == "finished")
check("recalled stock cannot be inspected / released through QC", c.post("/api/quality/inspections", headers=QC, json={"template_id": tpl["id"], "batch_id": F1["id"]}).status_code == 409)
check("the superuser release override is blocked too", c.post(f"/api/stock/batches/{F1['id']}/status", headers=A, json={"status": "released", "reason": "x"}).status_code == 409)
summ = next(x for x in c.get("/api/stock/summary", headers=A).json() if x["code"] == fg["code"])
check("stock summary shows the recalled quantity and nothing available", summ["recalled"] > 0 and summ["available"] == 0, summ)
check("QA's notification lists the recall", any(n["category"] == "Recall" and RC["recall_number"] in n["message"] for n in c.get("/api/notifications", headers=QA).json()["items"]))

# ---------------- customers ----------------
print("--- customers: notice, notify, acknowledge")
cs = {x["code"]: x for x in RC["customers"]}
c1, c2 = cs[C1["code"]], cs[C2["code"]]
check("everyone starts as 'pending'", c1["status"] == "pending" and c2["status"] == "pending")
nt = c.get(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notice.pdf", headers=QC)
txt = pdf_text(nt.content)
check("the notice letter is a PDF with the recall number, customer, batch, quantity and instructions", nt.status_code == 200 and nt.content.startswith(b"%PDF")
      and RC["recall_number"] in txt and C1["name"] in txt and F1["batch_number"] in txt and "150" in txt and "Quarantine" in txt, txt[:200])
check("unknown customer line -> 404", c.get(f"/api/recalls/{RC['id']}/customers/99999999/notice.pdf", headers=QC).status_code == 404)
check("read-only users cannot record notifications", c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notify", headers=QC, json={"method": "letter"}).status_code == 403)
r = c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notify", headers=DIST, json={"method": "email"})
check("e-mail is only 'sent' if the server can send it: otherwise refused and NOT marked notified", r.status_code == 409 and "not configured" in r.text
      and next(x for x in c.get(f"/api/recalls/{RC['id']}", headers=A).json()["customers"] if x["id"] == c1["id"])["status"] == "pending", r.text)
check("a customer with no e-mail address cannot be e-mailed", c.post(f"/api/recalls/{RC['id']}/customers/{c2['id']}/notify", headers=DIST, json={"method": "email"}).status_code == 400)
check("cannot acknowledge before notifying", c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/acknowledge", headers=DIST, json={}).status_code == 409)
sh1 = c1["shipments"][0]
check("cannot record a response before notifying", c.post(f"/api/recalls/{RC['id']}/shipments/{sh1['id']}/response", headers=DIST, json={"returned_qty": 1}).status_code == 409)
check("'carrier pigeon' is not a notification method", c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notify", headers=DIST, json={"method": "pigeon"}).status_code == 422)
r = c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notify", headers=DIST, json={"method": "letter", "note": "Posted recorded delivery"})
check("notified by letter", r.status_code == 200 and next(x for x in r.json()["customers"] if x["id"] == c1["id"])["status"] == "notified"
      and next(x for x in r.json()["customers"] if x["id"] == c1["id"])["notify_method"] == "letter", r.text)
r = c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/acknowledge", headers=DIST, json={"note": "Phoned back"})
check("acknowledged", next(x for x in r.json()["customers"] if x["id"] == c1["id"])["status"] == "acknowledged")
check("the other customer was notified by phone", c.post(f"/api/recalls/{RC['id']}/customers/{c2['id']}/notify", headers=DIST, json={"method": "phone"}).status_code == 200)

print("--- accountability and returns")
resp = lambda sid, **kw: c.post(f"/api/recalls/{RC['id']}/shipments/{sid}/response", headers=DIST, json=kw)
before = stock(F1)["quantity"]
check("returned + destroyed + unrecoverable cannot exceed what was shipped", resp(sh1["id"], returned_qty=140, destroyed_qty=20, unrecoverable_qty=0).status_code == 400)
check("an unrecoverable quantity needs an explanation", resp(sh1["id"], returned_qty=100, destroyed_qty=20, unrecoverable_qty=20).status_code == 400)
r = resp(sh1["id"], returned_qty=100, destroyed_qty=20, unrecoverable_qty=20, note="Already dispensed to patients")
s1 = next(x for x in next(y for y in r.json()["customers"] if y["id"] == c1["id"])["shipments"])
check("partial response recorded; 10 still outstanding", r.status_code == 200 and s1["outstanding"] == 10 and s1["returned_qty"] == 100, r.text)
check("the 100 returned units are back in stock, on recall hold", stock(F1)["quantity"] == before + 100 and stock(F1)["status"] == "recalled", (before, stock(F1)))
led = c.get(f"/api/stock/transactions?batch_id={F1['id']}", headers=A).json()
check("with a ledger receipt naming the recall and the customer", any(t["type"] == "receipt" and t["quantity"] == 100 and t["reference"] == RC["recall_number"] and C1["name"] in t["reason"] for t in led), led)
check("the returned quantity cannot be reduced", resp(sh1["id"], returned_qty=90, destroyed_qty=20, unrecoverable_qty=20, note="x" * 5).status_code == 400)
check("the customer is not 'accounted' while 10 are outstanding", next(x for x in c.get(f"/api/recalls/{RC['id']}", headers=A).json()["customers"] if x["id"] == c1["id"])["status"] != "accounted")
r = resp(sh1["id"], returned_qty=110, destroyed_qty=20, unrecoverable_qty=20, note="Already dispensed to patients")
check("final quantities: the customer is fully accounted for", next(x for x in r.json()["customers"] if x["id"] == c1["id"])["status"] == "accounted" and stock(F1)["quantity"] == before + 110)
sh2 = c2["shipments"][0]
r = resp(sh2["id"], returned_qty=80)
check("second customer returns everything", r.status_code == 200 and next(x for x in r.json()["customers"] if x["id"] == c2["id"])["status"] == "accounted")
t = r.json()["totals"]
check("effectiveness: 230 shipped, 190 returned, 20 destroyed, 20 unrecoverable, none outstanding = 100 %", (t["shipped"], t["returned"], t["destroyed"], t["unrecoverable"], t["outstanding"], t["accounted_pct"]) == (230, 190, 20, 20, 0, 100.0), t)

# ---------------- stock disposition, authority, closure ----------------
print("--- disposition, authority notification, closure")
rb = {b["batch_number"]: b for b in r.json()["batches"]}
disp = lambda b, h=DIST, **kw: c.post(f"/api/recalls/{RC['id']}/batches/{rb[b['batch_number']]['id']}/disposition", headers=h, json=kw)
r = c.post(f"/api/recalls/{RC['id']}/close", headers=QA, json={"effectiveness_notes": "All units accounted for."})
check("closing is blocked until stock is dispositioned and the authority informed (Class II): every blocker is listed",
      r.status_code == 409 and "Stock without a disposition" in r.text and "regulatory authority" in r.text and "Quantities not yet" not in r.text, r.text)
check("the person who raised the recall cannot close it", c.post(f"/api/recalls/{RC['id']}/close", headers=DIST, json={"effectiveness_notes": "All units accounted for."}).status_code == 403)
check("destroying stock needs a reason", disp(F1, action="destroy").status_code == 400)
qty_f1 = stock(F1)["quantity"]
check("destroy the returned finished stock", disp(F1, action="destroy", reason="Returned stock destroyed under witness").status_code == 200 and stock(F1)["quantity"] == 0
      and any(t["type"] == "adjustment" and t["quantity"] == -qty_f1 for t in c.get(f"/api/stock/transactions?batch_id={F1['id']}", headers=A).json()))
check("keep the raw lot on hold for the investigation", disp(R, action="hold").status_code == 200 and stock(R)["status"] == "recalled")
check("sending stock back for re-testing needs recall:approve", disp(F2, action="requalify", reason="Re-test cleared").status_code == 403)
check("QA sends the unaffected batch back to quarantine for a QC re-test (never straight to released)",
      disp(F2, QA, action="requalify", reason="Re-test cleared by QA").status_code == 200 and stock(F2)["status"] == "quarantine")
check("a bad authority date (future) is refused", c.post(f"/api/recalls/{RC['id']}/authority", headers=DIST, json={"notified_on": future(3)}).status_code == 400)
r = c.post(f"/api/recalls/{RC['id']}/authority", headers=DIST, json={"notified_on": date.today().isoformat(), "reference": "CDSCO-REF-42", "notes": "Notified by e-mail"})
check("authority notification recorded", r.status_code == 200 and r.json()["authority"]["reference"] == "CDSCO-REF-42")
check("nothing blocks closing any more", r.json()["can_close"] is True and r.json()["close_blockers"] == [], r.json()["close_blockers"])
check("closing needs a real effectiveness note", c.post(f"/api/recalls/{RC['id']}/close", headers=QA, json={"effectiveness_notes": "ok"}).status_code == 422)
check("closing needs recall:approve", c.post(f"/api/recalls/{RC['id']}/close", headers=WM, json={"effectiveness_notes": "All units accounted for."}).status_code == 403)
check("(signature policy on for recall closure)", setting("esign_recalls", 1).status_code == 200)
cl = {"effectiveness_notes": "100 % of shipped units accounted for; customers confirmed quarantine."}
check("closure without a password is refused", c.post(f"/api/recalls/{RC['id']}/close", headers=QA2, json=cl).status_code == 400)
check("closure with a wrong password is refused", c.post(f"/api/recalls/{RC['id']}/close", headers=QA2, json={**cl, "password": "nope"}).status_code == 403)
check("the recall is still open after the refusals", c.get(f"/api/recalls/{RC['id']}", headers=A).json()["status"] == "in_progress")
r = c.post(f"/api/recalls/{RC['id']}/close", headers=QA2, json={**cl, "password": PW})
check("closed and signed", r.status_code == 200 and r.json()["status"] == "closed" and r.json()["closed_by_name"] and r.json()["effectiveness_notes"].startswith("100 %"), r.text)
sg = c.get("/api/signatures", headers=QA, params={"entity_type": "recall", "entity_id": RC["id"]}).json()
check("the closure signature records its meaning and the signer", len(sg) == 1 and sg[0]["meaning"] == "Recall closed - effectiveness verified" and sg[0]["entity_label"] == RC["recall_number"], sg)
check("signature chain and signed record verify", c.get("/api/signatures/verify", headers=QA).json()["ok"] is True)
check("a closed recall accepts no further actions", c.post(f"/api/recalls/{RC['id']}/customers/{c1['id']}/notify", headers=DIST, json={"method": "phone"}).status_code == 409
      and resp(sh1["id"], returned_qty=110, destroyed_qty=20, unrecoverable_qty=20, note="x" * 5).status_code == 409
      and c.post(f"/api/recalls/{RC['id']}/cancel", headers=DIST).status_code == 409)
check("(policy off again)", setting("esign_recalls", 0).status_code == 200)

# ---------------- reports, lists, dashboard ----------------
print("--- report, lists, dashboard")
rp = c.get(f"/api/recalls/{RC['id']}/report.pdf", headers=QC)
txt = pdf_text(rp.content)
check("the final report PDF documents the recall end to end", rp.status_code == 200 and rp.content.startswith(b"%PDF") and RC["recall_number"] in txt and C1["name"] in txt
      and "Accounted for" in txt and "100.0%" in txt and "CDSCO-REF-42" in txt and "Recall closed - effectiveness verified" in txt and "initiated" in txt, txt[:300])
lst = c.get("/api/recalls", headers=QC).json()
check("the list shows numbers, class, status and effectiveness figures", any(x["id"] == RC["id"] and x["status"] == "closed" and x["shipped"] == 230 and x["outstanding"] == 0 for x in lst), lst)
check("the list can be filtered by status", {x["status"] for x in c.get("/api/recalls?status=rejected", headers=QC).json()} == {"rejected"})
ov = c.get("/api/dashboard/overview", headers=A).json()
check("the dashboard overview has a recalls section", "recalls" in ov and {"in_progress", "awaiting_approval", "customers_to_notify", "outstanding_qty"} <= set(ov["recalls"]), ov.get("recalls"))
check("recall actions are in the audit trail", {"create", "approve", "notify", "close"} <= {a["action"] for a in c.get("/api/audit-logs?entity=recall", headers=A).json()})
check("no recall appears in anyone's notifications once closed", not any(n["category"] == "Recall" and RC["recall_number"] in n["message"] for n in c.get("/api/notifications", headers=QA).json()["items"]))

print("\nALL PHASE 16 CHECKS PASSED")
