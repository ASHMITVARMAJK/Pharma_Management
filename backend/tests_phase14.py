"""Configurable approval workflows: defaults, validation, multi-step chains (roles / permissions / amount thresholds /
several approvers), segregation rules, in-flight snapshots, inbox, progress, history - for purchase orders, requisitions,
production plans, formulations and manufacturing orders.
Run from backend/ after `python seed.py`:   python tests_phase14.py   (creates test records)
"""
import os
import uuid
from datetime import date, timedelta

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient

from app.main import app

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


def make_role(name, perms):
    r = c.post("/api/roles", headers=A, json={"name": name, "permissions": perms})
    assert r.status_code == 200, r.text
    roles[name] = r.json()["id"]
    return r.json()["id"]


def make_user(tag, role, dept):
    email = f"{tag}{sfx}@test.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"E{tag}{sfx}".upper()[:20], "email": email, "full_name": f"{tag} {sfx}",
                                              "password": PW, "department_id": depts[dept], "role_ids": [roles[role]]})
    assert r.status_code == 200, r.text
    return r.json()["id"], login(email, PW)


MGR = make_role(f"Mgr14 {sfx}", ["po:read"])
DIR = make_role(f"Dir14 {sfx}", ["po:read", "pr:read", "dept:all"])  # dept:all so directors can see every department's records
proc_id, PROC = make_user("proc", "Procurement Manager", "Procurement")
proc2_id, PROC2 = make_user("proctwo", "Procurement Manager", "Procurement")
mgr1_id, MGR1 = make_user("mgrone", f"Mgr14 {sfx}", "Procurement")
mgr2_id, MGR2 = make_user("mgrtwo", f"Mgr14 {sfx}", "Procurement")
dir1_id, DIR1 = make_user("dirone", f"Dir14 {sfx}", "Administration")
dir2_id, DIR2 = make_user("dirtwo", f"Dir14 {sfx}", "Administration")
pm_id, PM = make_user("pm", "Production Manager", "Production")
pm2_id, PM2 = make_user("pmtwo", "Production Manager", "Production")
qa_id, QA = make_user("qa", "Quality Assurance Manager", "Quality Assurance")

wf = lambda t, h=A: next(w for w in c.get("/api/workflows", headers=h).json()["workflows"] if w["entity_type"] == t)
put = lambda t, steps, h=A: c.put(f"/api/workflows/{t}", headers=h, json={"steps": steps})
step = lambda name, **kw: {"name": name, **kw}

# ---------------- defaults ----------------
print("--- defaults and validation")
r = c.get("/api/workflows", headers=A)
check("six approval types, all at their defaults (one step, the original permission)", r.status_code == 200
      and {w["entity_type"] for w in r.json()["workflows"]} == {"purchase_order", "requisition", "production_plan", "formulation", "manufacturing_order", "recall"}
      and all(w["is_default"] and len(w["steps"]) == 1 for w in r.json()["workflows"]), r.text[:300])
check("defaults mirror the original rules", wf("purchase_order")["steps"][0]["permission"] == "po:approve"
      and wf("requisition")["steps"][0]["permission"] == "pr:approve" and wf("requisition")["steps"][0]["scope"] == "department"
      and wf("manufacturing_order")["steps"][0]["permission"] == "production:approve")
check("the editor lists the permissions and roles to choose from", "po:approve" in r.json()["permissions"] and f"Mgr14 {sfx}" in [x["name"] for x in r.json()["roles"]])
check("workflow:read needed to see workflows", c.get("/api/workflows", headers=PROC).status_code == 403)
check("workflow:write needed to change them", put("purchase_order", [step("Approval", permission="po:approve")], PROC).status_code == 403)
check("unknown type -> 404", put("invoice", [step("Approval", permission="po:approve")]).status_code == 404)
check("at least one step", put("purchase_order", []).status_code == 422)
check("step needs a real name", put("purchase_order", [step("x", permission="po:approve")]).status_code == 422)
check("choose a permission OR a role, not both", put("purchase_order", [step("Both", permission="po:approve", role_id=MGR)]).status_code == 400)
check("...and not neither", put("purchase_order", [step("Nobody")]).status_code == 400)
check("unknown permission rejected", put("purchase_order", [step("Bad", permission="po:everything")]).status_code == 400)
check("unknown role rejected", put("purchase_order", [step("Bad", role_id=999999)]).status_code == 400)
check("approvals per step limited to 1-5", put("purchase_order", [step("Bad", permission="po:approve", min_approvals=0)]).status_code == 422
      and put("purchase_order", [step("Bad", permission="po:approve", min_approvals=6)]).status_code == 422)
check("a purchase order has no department to require", put("purchase_order", [step("Dept", permission="po:approve", scope="department")]).status_code == 400)
check("a requisition has no value to threshold on", put("requisition", [step("Big", permission="pr:approve", min_amount=100)]).status_code == 400)
check("something must always apply: every step may not carry a threshold",
      put("purchase_order", [step("Big only", permission="po:approve", min_amount=1000)]).status_code == 400)
check("nothing was changed by the failed attempts", wf("purchase_order")["is_default"])

# ---------------- set-up records ----------------
raw = c.post("/api/materials", headers=A, json={"code": f"R14{sfx}", "name": f"Approval test API {sfx}", "unit": "kg"}).json()
fg = c.post("/api/materials", headers=A, json={"code": f"F14{sfx}", "name": f"Approval test tablet {sfx}", "unit": "tab",
                                               "is_finished_product": True, "shelf_life_months": 24}).json()
sup = c.post("/api/suppliers", headers=A, json={"code": f"S14{sfx}", "name": f"Approval Supplier {sfx}"}).json()


def new_po(qty, price):
    po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": raw["id"], "quantity": qty, "unit_price": price}]}).json()
    assert c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC).status_code == 200
    return po["id"]


po_status = lambda i: c.get(f"/api/purchase-orders/{i}", headers=A).json()["status"]
act = lambda path, h, **kw: c.post(path, headers=h, **kw)
approve_po = lambda i, h: act(f"/api/purchase-orders/{i}/approve", h)
prog = lambda t, i, h=A: c.get("/api/approvals/progress", headers=h, params={"type": t, "ids": str(i)}).json()[str(i)]
inbox = lambda h: c.get("/api/approvals/inbox", headers=h).json()
po_inbox = lambda h: [i["id"] for i in inbox(h) if i["type"] == "purchase_order"]

# ---------------- default behaviour is unchanged ----------------
print("--- default workflow = the original rule")
p0 = new_po(10, 5)
check("creator cannot approve own order", approve_po(p0, PROC).status_code == 403)
check("someone without po:approve cannot approve", approve_po(p0, MGR1).status_code == 403)
check("a holder of po:approve (different person) approves in one step", approve_po(p0, PROC2).status_code == 200 and po_status(p0) == "approved")
check("approving twice -> 409", approve_po(p0, PROC2).status_code == 409)
h = c.get(f"/api/approvals/history/purchase_order/{p0}", headers=A).json()
check("the decision is on record (who, step, when)", len(h) == 1 and h[0]["status"] == "approved" and h[0]["actions"][0]["user_id"] == proc2_id
      and h[0]["actions"][0]["action"] == "approve", h)

# ---------------- two-step PO workflow with a value threshold ----------------
print("--- purchase order: manager, then director above 1000")
r = put("purchase_order", [step("Manager review", role_id=MGR), step("Director sign-off", role_id=DIR, min_amount=1000)])
check("workflow saved", r.status_code == 200 and not r.json()["is_default"] and len(r.json()["steps"]) == 2 and r.json()["steps"][1]["role_name"] == f"Dir14 {sfx}", r.text)
check("the change is audited with old and new steps", any(a["entity"] == "approval_workflow" and a["entity_id"] == "purchase_order" and a["new_values"]["steps"][0]["name"] == "Manager review"
                                                         for a in c.get("/api/audit-logs?entity=approval_workflow", headers=A).json()))

small = new_po(10, 50)   # value 500: below the director threshold
check("creator still cannot approve", approve_po(small, PROC).status_code == 403)
r = approve_po(small, PROC2)
check("a permission holder who is not a Manager cannot take the Manager step (steps can require a role)", r.status_code == 403 and f"Mgr14 {sfx}" in r.text, r.text)
check("a Director cannot take the Manager step either", approve_po(small, DIR1).status_code == 403)
check("the Manager approves: a 500 order needs only the first step", approve_po(small, MGR1).status_code == 200 and po_status(small) == "approved")
pg = prog("purchase_order", small)
check("its round recorded one step only (the director step did not apply)", pg["status"] == "approved" and pg["total_steps"] == 1, pg)

big = new_po(10, 500)    # value 5000
pg = prog("purchase_order", big)
check("before anyone acts the preview shows both steps, step 1 current, and who may act", pg["status"] == "not_started" and pg["total_steps"] == 2
      and pg["steps"][0]["state"] == "current", pg)
check("progress says why the creator cannot act", "own" in (prog("purchase_order", big, PROC)["why_not"] or ""))
check("a manager sees they can act", prog("purchase_order", big, MGR1)["can_act"] is True)
check("a director cannot act yet", prog("purchase_order", big, DIR1)["can_act"] is False)
check("inbox: the manager has it, the director does not yet, nor does the creator", big in po_inbox(MGR1)
      and big not in po_inbox(DIR1) and big not in po_inbox(PROC))
check("manager's notification points to the inbox", any(n["link"] == "/approvals" and "awaiting your approval" in n["message"]
                                                         for n in c.get("/api/notifications", headers=MGR1).json()["items"]))
r = approve_po(big, MGR1)
check("first approval recorded but the order is still pending (the Director step remains)", r.status_code == 200 and r.json()["status"] == "pending_approval"
      and r.json()["approved_by"] is None, r.text)
pg = prog("purchase_order", big)
check("progress: step 1 done by the manager, step 2 current", pg["steps"][0]["state"] == "done" and pg["steps"][0]["approvals"][0]["user_id"] == mgr1_id
      and pg["steps"][1]["state"] == "current" and pg["current_step"] == 2 and pg["status"] == "pending", pg)
check("the same manager cannot approve again", approve_po(big, MGR1).status_code == 403)
check("another manager cannot take the Director step", approve_po(big, MGR2).status_code == 403)
it = [i for i in inbox(DIR1) if i["type"] == "purchase_order" and i["id"] == big]
check("inbox: now it is the director's, showing step 2 of 2 and who approved before",
      len(it) == 1 and it[0]["step_no"] == 2 and it[0]["of"] == 2 and it[0]["step"] == "Director sign-off" and f"mgrone {sfx}" in it[0]["approved_so_far"][0]
      and it[0]["amount"] == 5000, it)
check("and no longer the manager's", big not in po_inbox(MGR1))
check("the step approval is audited", any(a["action"] == "approve_step" and a["entity_id"] == str(big) and a["new_values"]["step"] == "Manager review"
                                          for a in c.get("/api/audit-logs?entity=purchase_order", headers=A).json()))
check("the director approves: the order is approved", approve_po(big, DIR1).status_code == 200 and po_status(big) == "approved")
po = c.get(f"/api/purchase-orders/{big}", headers=A).json()
check("approved_by is the final approver", po["approved_by"] == dir1_id, po)
h = c.get(f"/api/approvals/history/purchase_order/{big}", headers=A).json()
check("history lists both decisions in order", [(a["step_no"], a["user_id"]) for a in h[0]["actions"]] == [(1, mgr1_id), (2, dir1_id)], h)

print("--- segregation: one person cannot approve two steps (not even an administrator)")
adm = new_po(10, 500)
check("admin qualifies for any step and approves step 1", approve_po(adm, A).status_code == 200 and po_status(adm) == "pending_approval")
r = approve_po(adm, A)
check("admin cannot also take step 2", r.status_code == 403 and "different person" in r.text, r.text)
check("a director completes it", approve_po(adm, DIR2).status_code == 200 and po_status(adm) == "approved")

print("--- rejection at a later step")
rej = new_po(10, 500)
approve_po(rej, MGR1)
r = act(f"/api/purchase-orders/{rej}/reject", MGR2)
check("a manager cannot reject at the director step", r.status_code == 403)
r = act(f"/api/purchase-orders/{rej}/reject", DIR1)
check("the director rejects: order rejected", r.status_code == 200 and r.json()["status"] == "rejected", r.text)
h = c.get(f"/api/approvals/history/purchase_order/{rej}", headers=A).json()
check("history shows the approval and the rejection", h[0]["status"] == "rejected" and [a["action"] for a in h[0]["actions"]] == ["approve", "reject"], h)
check("a rejected order cannot be approved", approve_po(rej, DIR2).status_code == 409)

print("--- several approvers at one step, and in-flight rounds are not changed by edits")
check("two managers needed", put("purchase_order", [step("Two managers", role_id=MGR, min_approvals=2)]).status_code == 200)
two = new_po(10, 5)
approve_po(two, MGR1)
check("one of two approvals: still pending", po_status(two) == "pending_approval" and prog("purchase_order", two)["steps"][0]["approvals"][0]["user_id"] == mgr1_id)
check("the same person cannot be the second approver", approve_po(two, MGR1).status_code == 403)
check("a second manager completes it", approve_po(two, MGR2).status_code == 200 and po_status(two) == "approved")
snap = new_po(10, 5)
approve_po(snap, MGR1)
check("(edit the workflow while an order is half-approved)", put("purchase_order", [step("Anyone with po:approve", permission="po:approve")]).status_code == 200)
check("the in-flight order still follows the rules it started with: a single po:approve holder is not enough",
      approve_po(snap, PROC2).status_code == 403)
check("...a second manager still completes it", approve_po(snap, MGR2).status_code == 200 and po_status(snap) == "approved")
new = new_po(10, 5)
check("a new order follows the new rules (one po:approve holder)", approve_po(new, PROC2).status_code == 200 and po_status(new) == "approved")
check("(back to two managers)", put("purchase_order", [step("Two managers", role_id=MGR, min_approvals=2)]).status_code == 200)
cx = new_po(10, 5)
approve_po(cx, MGR1)
check("cancelling a half-approved order closes its approval round", act(f"/api/purchase-orders/{cx}/cancel", PROC).status_code == 200
      and c.get(f"/api/approvals/history/purchase_order/{cx}", headers=A).json()[-1]["status"] == "cancelled")
check("cancelled orders leave the inbox", cx not in po_inbox(MGR2))
check("reset to default", c.post("/api/workflows/purchase_order/reset", headers=A).json()["is_default"] is True)

# ---------------- requisition: department step, then a director ----------------
print("--- requisition: department approval, then a director")
check("2-step requisition workflow", put("requisition", [step("Department approval", permission="pr:approve", scope="department"),
                                                         step("Procurement director", role_id=DIR)]).status_code == 200)
rq = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": raw["id"], "quantity": 5}]}).json()
c.post(f"/api/requisitions/{rq['id']}/submit", headers=PM)
req = lambda: c.get(f"/api/requisitions/{rq['id']}", headers=A).json()
check("another department cannot decide it (department rule still holds)", act(f"/api/requisitions/{rq['id']}/approve", QA).status_code in (403, 404))
check("the requester cannot approve", act(f"/api/requisitions/{rq['id']}/approve", PM).status_code == 403)
check("a director cannot take the department step... (dept:all lets them in as 'department' scope, but the role is for step 2: they hold pr:read only)",
      act(f"/api/requisitions/{rq['id']}/approve", DIR1, json={}).status_code == 403)
check("a colleague from the department approves step 1: still pending", act(f"/api/requisitions/{rq['id']}/approve", PM2, json={}).status_code == 200
      and req()["status"] == "pending_approval")
check("rejecting needs a comment", act(f"/api/requisitions/{rq['id']}/reject", DIR1, json={}).status_code in (400, 422))
check("the department colleague cannot also take step 2", act(f"/api/requisitions/{rq['id']}/approve", PM2, json={}).status_code == 403)
check("the director approves: requisition approved", act(f"/api/requisitions/{rq['id']}/approve", DIR1, json={}).status_code == 200 and req()["status"] == "approved")
rq2 = c.post("/api/requisitions", headers=PM, json={"items": [{"material_id": raw["id"], "quantity": 5}]}).json()
c.post(f"/api/requisitions/{rq2['id']}/submit", headers=PM)
act(f"/api/requisitions/{rq2['id']}/approve", PM2, json={})
r = act(f"/api/requisitions/{rq2['id']}/reject", DIR1, json={"comment": "not now"})
check("the director rejects with a comment", r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision_comment"] == "not now", r.text)
c.post("/api/workflows/requisition/reset", headers=A)

# ---------------- formulation, production plan, manufacturing order ----------------
print("--- formulation / plan / manufacturing order: production manager, then a director")
chain = lambda t: put(t, [step("Production check", permission="production:approve"), step("Director authorization", role_id=DIR)]).status_code == 200
f1 = c.post("/api/production/formulations", headers=PM, json={"product_id": fg["id"], "batch_size": 1000, "items": [{"material_id": raw["id"], "quantity": 100}]}).json()
check("(default) a formulation is approved by one other production manager", act(f"/api/production/formulations/{f1['id']}/approve", PM2).json()["status"] == "approved")
check("2-step formulation workflow", chain("formulation"))
f2 = c.post("/api/production/formulations", headers=PM, json={"product_id": fg["id"], "batch_size": 1000, "items": [{"material_id": raw["id"], "quantity": 90}]}).json()
check("the author cannot approve", act(f"/api/production/formulations/{f2['id']}/approve", PM).status_code == 403)
r = act(f"/api/production/formulations/{f2['id']}/approve", PM2)
check("step 1 approved: still a draft, and the old version stays in force", r.status_code == 200 and r.json()["status"] == "draft", r.text)
fl = {f["id"]: f for f in c.get(f"/api/production/formulations?product_id={fg['id']}", headers=A).json()}
check("the current approved version is untouched until the last step", fl[f1["id"]]["status"] == "approved")
check("same person cannot do step 2", act(f"/api/production/formulations/{f2['id']}/approve", PM2).status_code == 403)
check("the director approves: v2 approved and v1 obsolete", act(f"/api/production/formulations/{f2['id']}/approve", DIR1).json()["status"] == "approved"
      and {f["id"]: f["status"] for f in c.get(f"/api/production/formulations?product_id={fg['id']}", headers=A).json()}[f1["id"]] == "obsolete")
c.post("/api/workflows/formulation/reset", headers=A)

check("2-step plan workflow", chain("production_plan"))
plan = c.post("/api/production/plans", headers=PM, json={"product_id": fg["id"], "planned_qty": 100, "planned_start": future(3), "planned_end": future(5)}).json()
r = act(f"/api/production/plans/{plan['id']}/approve", PM2)
check("plan step 1: still a draft", r.status_code == 200 and r.json()["status"] == "draft", r.text)
check("an unapproved plan cannot become an order", act(f"/api/production/plans/{plan['id']}/create-order", PM).status_code == 409)
check("director approves: plan approved", act(f"/api/production/plans/{plan['id']}/approve", DIR1).json()["status"] == "approved")
c.post("/api/workflows/production_plan/reset", headers=A)

# stock for the manufacturing order (purchase order workflow is back at its default)
po = c.post("/api/purchase-orders", headers=PROC, json={"supplier_id": sup["id"], "items": [{"material_id": raw["id"], "quantity": 300, "unit_price": 1}]}).json()
c.post(f"/api/purchase-orders/{po['id']}/submit", headers=PROC)
check("raw material PO approved (default workflow)", approve_po(po["id"], A).status_code == 200)
c.post("/api/goods-receipts", headers=A, json={"po_id": po["id"], "warehouse_id": c.get("/api/warehouses", headers=A).json()[0]["id"], "items": [
    {"po_item_id": po["items"][0]["id"], "quantity": 300, "supplier_batch_no": f"SB14{sfx}", "expiry_date": future(300)}]})
rb = c.get(f"/api/stock/batches?material_id={raw['id']}", headers=A).json()[0]
c.post(f"/api/stock/batches/{rb['id']}/status", headers=A, json={"status": "released", "reason": "ok"})
fid = next(f["id"] for f in c.get(f"/api/production/formulations?product_id={fg['id']}&status=approved", headers=A).json())
mo = c.post("/api/production/orders", headers=PM, json={"formulation_id": fid, "planned_qty": 1000}).json()
check("2-step manufacturing-order workflow", chain("manufacturing_order"))
r = act(f"/api/production/orders/{mo['id']}/authorize", PM2)
check("step 1: the order stays planned and NOTHING is reserved yet", r.status_code == 200 and r.json()["status"] == "planned" and r.json()["allocations"] == [], r.text)
check("it cannot be started before the last step", act(f"/api/production/orders/{mo['id']}/start", PM).status_code == 409)
check("the author cannot take step 2", act(f"/api/production/orders/{mo['id']}/authorize", PM).status_code == 403)
r = act(f"/api/production/orders/{mo['id']}/authorize", DIR1)
check("director authorizes: authorized and the materials are reserved", r.status_code == 200 and r.json()["status"] == "authorized"
      and sum(a["quantity"] for a in r.json()["allocations"]) > 0, r.text)
c.post("/api/workflows/manufacturing_order/reset", headers=A)

# ---------------- progress / history input handling ----------------
print("--- progress and history endpoints")
check("progress needs a login", c.get("/api/approvals/progress", params={"type": "purchase_order", "ids": "1"}).status_code == 401)
check("unknown type -> 404", c.get("/api/approvals/progress", headers=A, params={"type": "nope", "ids": "1"}).status_code == 404)
check("bad ids -> 400", c.get("/api/approvals/progress", headers=A, params={"type": "purchase_order", "ids": "a,b"}).status_code == 400)
check("several ids at once", set(c.get("/api/approvals/progress", headers=A, params={"type": "purchase_order", "ids": f"{small},{big}"}).json()) == {str(small), str(big)})
check("history of a record with no rounds is empty", c.get("/api/approvals/history/purchase_order/99999999", headers=A).json() == [])

print("--- leave the system as it was")
for t in ("purchase_order", "requisition", "production_plan", "formulation", "manufacturing_order"):
    c.post(f"/api/workflows/{t}/reset", headers=A)
check("every workflow is back at its default", all(w["is_default"] for w in c.get("/api/workflows", headers=A).json()["workflows"]))

print("\nALL PHASE 14 CHECKS PASSED")
