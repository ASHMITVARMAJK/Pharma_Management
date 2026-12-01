"""Electronic signatures: password re-entry, signature manifestation, binding to the record, append-only hash chain,
failed-attempt logging / lockout, policies (QC release, SOP approval, SOP acknowledgement), signed approval-workflow steps,
verification (tampering is detected).
Run from backend/ after `python seed.py`:   python tests_phase15.py   (creates test records)
"""
import io
import os
import re
import uuid
from datetime import date, timedelta

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.config import settings as cfg
from app.db.session import SessionLocal
from app.main import app
from app.models import ElectronicSignature, PurchaseOrderItem

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {ascii(extra)[:500]}"))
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


def make_user(tag, role, dept, designation=None):
    email = f"{tag}{sfx}@test.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"E{tag}{sfx}".upper()[:20], "email": email, "full_name": f"{tag} {sfx}",
                                              "password": PW, "department_id": depts[dept], "role_ids": [roles[role]], "designation": designation})
    assert r.status_code == 200, r.text
    return r.json()["id"], f"{tag} {sfx}", login(email, PW)


qc_id, qc_name, QC = make_user("qc", "Quality Control Officer", "Quality Control")
qa_id, qa_name, QA = make_user("qa", "Quality Assurance Manager", "Quality Assurance", "QA Head")
doc_id, doc_name, DOC = make_user("docoff", "Documentation Officer", "Quality Assurance")
proc_id, proc_name, PROC = make_user("proc", "Procurement Manager", "Procurement")
proc2_id, proc2_name, PROC2 = make_user("proctwo", "Procurement Manager", "Procurement")
mg_id, mg_name, MG = make_user("mg", "Management / Read-only", "Administration")

setting = lambda k, v, h=A: c.put(f"/api/settings/{k}", headers=h, json={"value": v})
sigs = lambda **p: c.get("/api/signatures", headers=QA, params=p).json()
verify = lambda: c.get("/api/signatures/verify", headers=QA).json()
audit_actions = lambda entity=None: [a["action"] for a in c.get("/api/audit-logs", headers=A, params={"entity": entity, "limit": 500} if entity else {"limit": 500}).json()]

# ---------------- policies and access ----------------
print("--- policies and access")
st = c.get("/api/settings", headers=A).json()
check("signature policies are off by default", st["esign_inspections"] == 0 and st["esign_documents"] == 0 and st["esign_training"] == 0, st)
check("only 0 or 1", setting("esign_inspections", 2).status_code == 400)
check("changing a policy needs setting:write", setting("esign_inspections", 1, QA).status_code == 403)
check("viewing signatures needs signature:read", c.get("/api/signatures", headers=QC).status_code == 403 and c.get("/api/signatures/verify", headers=MG).status_code == 403)
check("QA can view signatures", c.get("/api/signatures", headers=QA).status_code == 200)
check("signatures need a login", c.get("/api/signatures").status_code == 401)
for method in ("put", "delete", "post", "patch"):
    r = getattr(c, method)("/api/signatures/1", headers=A)
    check(f"there is no way to {method.upper()} a signature through the API", r.status_code in (404, 405), r.status_code)
check("nothing to verify yet is fine", verify()["ok"] is True)

# ---------------- stock to inspect ----------------
raw = c.post("/api/materials", headers=A, json={"code": f"R15{sfx}", "name": f"Signing test API {sfx}", "unit": "kg"}).json()
sup = c.post("/api/suppliers", headers=A, json={"code": f"S15{sfx}", "name": f"Signing Supplier {sfx}"}).json()
wh = c.get("/api/warehouses", headers=A).json()[0]["id"]
po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": raw["id"], "quantity": 100, "unit_price": 3}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC)
c.post(f"/api/purchase-orders/{po['id']}/approve", headers=A)
for n in range(3):
    c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": wh, "items": [
        {"po_item_id": po["items"][0]["id"], "quantity": 30, "supplier_batch_no": f"SB15{sfx}{n}", "expiry_date": future(300)}]})
batches = sorted([b for b in c.get(f"/api/stock/batches?material_id={raw['id']}", headers=A).json()], key=lambda b: b["id"])
check("three quarantined batches to inspect", len(batches) == 3 and all(b["status"] == "quarantine" for b in batches))
tpl = next(t for t in c.get("/api/quality/templates", headers=QC).json() if t["stage"] == "incoming" and t["material_id"] is None)
P = {p["name"]: p["id"] for p in tpl["parameters"]}


def tested_inspection(batch):
    i = c.post("/api/quality/inspections", headers=QC, json={"template_id": tpl["id"], "batch_id": batch["id"]}).json()
    r = c.put(f"/api/quality/inspections/{i['id']}/results", headers=QC, json=[
        {"parameter_id": P["Assay"], "value": 100.0}, {"parameter_id": P["Moisture"], "value": 0.2}, {"parameter_id": P["Appearance"], "passed": True}])
    assert r.status_code == 200 and r.json()["status"] == "tested", r.text
    return i["id"]


decide = lambda iid, body, h=QA: c.post(f"/api/quality/inspections/{iid}/decision", headers=h, json=body)
bstatus = lambda b: next(x for x in c.get(f"/api/stock/batches?material_id={raw['id']}&in_stock_only=false", headers=A).json() if x["id"] == b["id"])["status"]

# ---------------- QC release: policy off, then on ----------------
print("--- QC release decision")
i1 = tested_inspection(batches[0])
check("policy off: release works without a signature (unchanged behaviour)", decide(i1, {"decision": "approved"}).status_code == 200 and bstatus(batches[0]) == "released"
      and sigs(entity_type="inspection", entity_id=i1) == [])
check("policy switched on", setting("esign_inspections", 1).status_code == 200)
i2 = tested_inspection(batches[1])
r = decide(i2, {"decision": "approved"})
check("no password -> the decision is refused and the batch stays quarantined", r.status_code == 400 and "signature" in r.text.lower() and bstatus(batches[1]) == "quarantine", r.text)
check("rejecting still needs remarks (checked before the password)", decide(i2, {"decision": "rejected", "password": PW}).status_code == 400)
r = decide(i2, {"decision": "approved", "password": "wrong-password"})
check("wrong password -> refused (403), nothing changed, nothing signed", r.status_code == 403 and "incorrect password" in r.text and bstatus(batches[1]) == "quarantine"
      and sigs(entity_type="inspection", entity_id=i2) == [], r.text)
check("the refused attempt is in the audit trail", "sign_failed" in audit_actions("inspection"))
check("the inspector cannot approve their own inspection even with a password", decide(i2, {"decision": "approved", "password": PW}, QC).status_code == 403)
r = decide(i2, {"decision": "approved", "password": PW, "remarks": "Meets specification"})
check("correct password -> released and signed", r.status_code == 200 and bstatus(batches[1]) == "released", r.text)
sg = sigs(entity_type="inspection", entity_id=i2)
check("exactly one signature, with the signer's printed name, code, role and the meaning", len(sg) == 1 and sg[0]["signer_name"] == qa_name and sg[0]["employee_code"].startswith("EQA")
      and sg[0]["designation"] == "QA Head" and sg[0]["meaning"] == "Approved for release" and sg[0]["entity_label"].startswith("QC-")
      and sg[0]["comment"] == "Meets specification", sg)
check("the manifestation reads meaning - name - date/time", re.fullmatch(r"Approved for release - .+ - \d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC", sg[0]["manifest"]) and qa_name in sg[0]["manifest"], sg[0]["manifest"])
check("it carries a content hash and a chained signature hash (64 hex each)", re.fullmatch(r"[0-9a-f]{64}", sg[0]["content_hash"]) and re.fullmatch(r"[0-9a-f]{64}", sg[0]["signature_hash"]))
check("signing is audited", "sign" in audit_actions("inspection"))
i3 = tested_inspection(batches[2])
check("a signed rejection works too and is recorded with its meaning", decide(i3, {"decision": "rejected", "remarks": "Out of trend", "password": PW}).status_code == 200
      and bstatus(batches[2]) == "rejected" and sigs(entity_type="inspection", entity_id=i3)[0]["meaning"] == "Rejected")
check("signatures of one record are visible to anyone who can see the record",
      len(c.get(f"/api/signatures/record/inspection/{i2}", headers=PROC).json()) == 1)
check("different records have different content hashes", sigs(entity_type="inspection", entity_id=i2)[0]["content_hash"] != sigs(entity_type="inspection", entity_id=i3)[0]["content_hash"])
check("policy switched off again", setting("esign_inspections", 0).status_code == 200)

# ---------------- SOP approval and acknowledgement ----------------
print("--- SOP approval and acknowledgement")
PDF = b"%PDF-1.4\n% signing test " + sfx.encode() + b"\n%%EOF"
d = c.post("/api/documents", headers=DOC, data={"title": f"Signed SOP {sfx}", "category": "SOP"}, files={"file": ("sop.pdf", io.BytesIO(PDF), "application/pdf")}).json()
v1 = d["open_version"]
c.post(f"/api/documents/versions/{v1['id']}/submit", headers=DOC)
check("policy on for documents and training", setting("esign_documents", 1).status_code == 200 and setting("esign_training", 1).status_code == 200)
review = lambda body, h=QA: c.post(f"/api/documents/versions/{v1['id']}/review", headers=h, json=body)
check("approval without password refused", review({"decision": "approved"}).status_code == 400)
check("approval with a wrong password refused", review({"decision": "approved", "password": "nope"}).status_code == 403)
cur = next(x for x in c.get("/api/documents", headers=QA).json() if x["id"] == d["id"])
check("the version is still in review", cur["open_version"]["status"] == "in_review", cur.get("open_version"))
r = review({"decision": "approved", "password": PW, "comment": "Approved for use"})
check("approval with the password works", r.status_code == 200 and r.json()["current_version"]["version_no"] == 1, r.text)
sg = sigs(entity_type="document_version", entity_id=v1["id"])
check("SOP signature: meaning, label with document number and version", len(sg) == 1 and sg[0]["meaning"] == "Approved for use" and sg[0]["entity_label"] == f"{d['doc_number']} v1", sg)
ack = lambda body=None, h=PROC: c.post(f"/api/documents/{d['id']}/acknowledge", headers=h, **({"json": body} if body is not None else {}))
check("acknowledging without a password is refused", ack().status_code == 400)
check("...and with a wrong one", ack({"password": "bad"}).status_code == 403)
r = ack({"password": PW})
check("signed 'read and understood' is recorded as training", r.status_code == 200, r.text)
sg = sigs(entity_type="document_version", entity_id=v1["id"], user_id=proc_id)
check("the acknowledgement signature has the reader's name and meaning", len(sg) == 1 and sg[0]["meaning"] == "Read and understood" and sg[0]["signer_name"] == proc_name, sg)
check("acknowledging twice is refused and adds no second signature", ack({"password": PW}).status_code == 409 and len(sigs(entity_type="document_version", entity_id=v1["id"], user_id=proc_id)) == 1)
check("policies switched off again", setting("esign_documents", 0).status_code == 200 and setting("esign_training", 0).status_code == 200)
r = ack({"password": PW}, PROC2)
check("a voluntary signature is allowed even when the policy is off", r.status_code == 200 and len(sigs(entity_type="document_version", entity_id=v1["id"], user_id=proc2_id)) == 1)

# ---------------- signed approval-workflow steps ----------------
print("--- signed workflow steps")
wf = lambda steps: c.put("/api/workflows/purchase_order", headers=A, json={"steps": steps})
check("a step can require an e-signature", wf([{"name": "Signed approval", "permission": "po:approve", "signature": True}]).status_code == 200
      and c.get("/api/workflows", headers=A).json()["workflows"][0]["steps"][0]["signature"] is True)


def new_po(price):
    p = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": raw["id"], "quantity": 10, "unit_price": price}]}).json()
    c.post(f"/api/purchase-orders/{p['id']}/submit", headers=PROC)
    return p["id"]


p1, p2 = new_po(5), new_po(6)
pg = c.get("/api/approvals/progress", headers=PROC2, params={"type": "purchase_order", "ids": str(p1)}).json()[str(p1)]
check("progress tells the UI that the current step needs a signature", pg["requires_signature"] is True and pg["steps"][0]["signature"] is True, pg)
check("so does the inbox", any(i["id"] == p1 and i["requires_signature"] for i in c.get("/api/approvals/inbox", headers=PROC2).json() if i["type"] == "purchase_order"))
ap = lambda pid, body=None, h=PROC2: c.post(f"/api/purchase-orders/{pid}/approve", headers=h, **({"json": body} if body is not None else {}))
check("approving without a password is refused", ap(p1).status_code == 400 and c.get(f"/api/purchase-orders/{p1}", headers=A).json()["status"] == "pending_approval")
check("wrong password refused", ap(p1, {"password": "x"}).status_code == 403)
check("...it is logged even for a workflow step, and the refused attempt left no approval round behind",
      "sign_failed" in audit_actions("purchase_order") and c.get(f"/api/approvals/history/purchase_order/{p1}", headers=A).json() == [])
check("the creator is still blocked (before any password is checked)", ap(p1, {"password": PW}, PROC).status_code == 403)
r = ap(p1, {"password": PW, "comment": "ok to buy"})
check("correct password -> approved", r.status_code == 200 and r.json()["status"] == "approved", r.text)
h = c.get(f"/api/approvals/history/purchase_order/{p1}", headers=A).json()[0]["actions"][0]
check("the approval record points at the signature, shown in full", h["signature_id"] and h["signature"].startswith("Approved - Signed approval - ") and proc2_name in h["signature"], h)
sg1 = sigs(entity_type="purchase_order", entity_id=p1)[0]
r = ap(p2, {"password": PW}, MG)
check("someone who may not approve is refused before signing", r.status_code == 403 and sigs(entity_type="purchase_order", entity_id=p2) == [], r.text)
ap(p2, {"password": PW})
sg2 = sigs(entity_type="purchase_order", entity_id=p2)[0]
check("two orders with different content have different content hashes", sg1["content_hash"] != sg2["content_hash"])
p3 = new_po(7)
r = c.post(f"/api/purchase-orders/{p3}/reject", headers=PROC2, json={"password": PW, "comment": "too expensive"})
check("a signed rejection is recorded", r.status_code == 200 and r.json()["status"] == "rejected"
      and sigs(entity_type="purchase_order", entity_id=p3)[0]["meaning"] == "Rejected - Signed approval", r.text)
check("(workflow back to standard)", c.post("/api/workflows/purchase_order/reset", headers=A).json()["is_default"] is True)

# ---------------- lockout ----------------
print("--- repeated wrong passwords while signing")
lk_id, lk_name, LK = make_user("lock", "Quality Assurance Manager", "Quality Assurance")
check("(policy on)", setting("esign_inspections", 1).status_code == 200)
c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": wh, "items": [
    {"po_item_id": po["items"][0]["id"], "quantity": 10, "supplier_batch_no": f"SB15L{sfx}", "expiry_date": future(300)}]})
fresh = next(b for b in c.get(f"/api/stock/batches?material_id={raw['id']}&in_stock_only=false", headers=A).json() if b["status"] == "quarantine")
ii = tested_inspection(fresh)
codes = []
for n in range(cfg.LOCKOUT_ATTEMPTS):
    codes.append(decide(ii, {"decision": "approved", "password": f"wrong{n}"}, LK).status_code)
check(f"{cfg.LOCKOUT_ATTEMPTS} wrong passwords in a row are refused (403)", codes == [403] * cfg.LOCKOUT_ATTEMPTS, codes)
r = decide(ii, {"decision": "approved", "password": PW}, LK)
check("then the account is locked: even the right password is refused (429), as with sign-in", r.status_code == 429, r.text)
check("signing attempts and sign-in share the lockout", c.post("/api/auth/login", data={"username": f"lock{sfx}@test.com", "password": PW}).status_code == 429)
check("every failed attempt was logged", audit_actions("inspection").count("sign_failed") >= cfg.LOCKOUT_ATTEMPTS + 1)
check("(policy off)", setting("esign_inspections", 0).status_code == 200)

# ---------------- integrity verification ----------------
print("--- verification and tamper detection")
v = verify()
check("the chain is intact and every record still matches what was signed", v["ok"] is True and v["total"] >= 8 and v["chain_intact"] and not v["record_changed_since_signing"], v)
rows = c.get("/api/signatures", headers=QA, params={"limit": 1000}).json()
check("signatures are numbered in order, newest first", [r["id"] for r in rows] == sorted((r["id"] for r in rows), reverse=True))

target = sg1["id"]
with SessionLocal() as db:
    row = db.get(ElectronicSignature, target)
    orig_meaning = row.meaning
    row.meaning = "Approved - forged"
    db.commit()
v = verify()
check("altering a signature (even its wording) is detected, and the chain flags exactly that row", v["chain_intact"] is False and [p["id"] for p in v["chain_problems"]] == [target]
      and "altered" in v["chain_problems"][0]["reason"], v)
with SessionLocal() as db:
    db.get(ElectronicSignature, target).meaning = orig_meaning
    db.commit()
check("restoring it makes the chain verify again", verify()["chain_intact"] is True)

with SessionLocal() as db:  # change the signed purchase order after it was signed
    item = db.scalar(select(PurchaseOrderItem).where(PurchaseOrderItem.po_id == p1))
    old_price = item.unit_price
    item.unit_price = old_price + 100
    db.commit()
v = verify()
check("changing the record after it was signed is detected (the signature no longer matches the content)", target in v["record_changed_since_signing"] and v["chain_intact"] is True
      and v["ok"] is False, v)
with SessionLocal() as db:
    db.scalar(select(PurchaseOrderItem).where(PurchaseOrderItem.po_id == p1)).unit_price = old_price
    db.commit()
check("put back, it verifies again", verify()["ok"] is True)

with SessionLocal() as db:  # removing a signature from the middle of the chain
    mid = db.scalar(select(ElectronicSignature).where(ElectronicSignature.id == sigs(entity_type="inspection", entity_id=i3)[0]["id"]))
    snapshot = {k: getattr(mid, k) for k in ("user_id", "signer_name", "employee_code", "designation", "department", "meaning", "entity_type", "entity_id",
                                             "entity_label", "comment", "content_hash", "signed_at", "prev_hash", "signature_hash")}
    mid_id = mid.id
    db.delete(mid)
    db.commit()
v = verify()
check("deleting a signature from the middle is detected: the next one no longer follows on", v["chain_intact"] is False and len(v["chain_problems"]) >= 1
      and "removed or altered" in v["chain_problems"][0]["reason"], v)
with SessionLocal() as db:
    db.add(ElectronicSignature(id=mid_id, **snapshot))
    db.commit()
check("restored, the chain is whole again", verify()["ok"] is True)

print("--- leave the system as it was")
for k in ("esign_inspections", "esign_documents", "esign_training"):
    setting(k, 0)
check("all policies off", all(v == 0 for k, v in c.get("/api/settings", headers=A).json().items() if k.startswith("esign_")))
print("\nALL PHASE 15 CHECKS PASSED")
