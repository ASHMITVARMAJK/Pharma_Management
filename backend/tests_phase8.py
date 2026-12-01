"""Phase 8 checks: controlled documents, secure upload, training, reports (JSON/Excel/PDF), notifications,
settings, password policy, lockout, rate limiting, security headers, audit trail.
Run from backend/ after `python seed.py`:   python tests_phase8.py
"""
import io
import os
import uuid

os.environ["LOGIN_RATE_PER_MIN"] = "1000"  # keep the per-IP login limiter out of the way (it is tested explicitly below)

from fastapi.testclient import TestClient

from app.core import guard
from app.core.config import settings
from app.main import app

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw="Passw0rd!"):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


A = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r["id"] for r in c.get("/api/roles", headers=A).json()}


def mkuser(tag, role):
    email = f"{tag}{sfx}@pharmaerp.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"T-{tag}{sfx}", "email": email, "full_name": f"{tag} {sfx}",
                                              "password": "Passw0rd!", "role_ids": [roles[role]]})
    assert r.status_code == 200, r.text
    return login(email), email, r.json()["id"]


doc_o, _, doc_id = mkuser("docoff", "Documentation Officer")
qa, _, qa_id = mkuser("qa", "Quality Assurance Manager")
proc, proc_email, proc_id = mkuser("proc", "Procurement Manager")
PDF = b"%PDF-1.4\n% test document " + sfx.encode() + b"\n%%EOF"


def upload(headers, name="sop.pdf", content=PDF, **fields):
    data = {"title": f"SOP {sfx}", "category": "SOP", **fields}
    return c.post("/api/documents", headers=headers, data=data, files={"file": (name, io.BytesIO(content), "application/pdf")})


# ---------- password policy ----------
r = c.post("/api/users", headers=A, json={"employee_code": f"W{sfx}", "email": f"weak{sfx}@pharmaerp.com", "full_name": "w", "password": "short1"})
check("weak password rejected (422)", r.status_code == 422)
r = c.post("/api/users", headers=A, json={"employee_code": f"W{sfx}", "email": f"weak{sfx}@pharmaerp.com", "full_name": "w", "password": "onlyletters"})
check("password without a digit rejected (422)", r.status_code == 422)

# ---------- documents: upload validation ----------
check("documents need auth", c.get("/api/documents").status_code == 401)
check("read-only role cannot upload (403)", upload(proc).status_code == 403)
check("disallowed extension rejected", upload(doc_o, name="malware.exe", content=b"MZ\x90\x00").status_code == 400)
check("content/extension mismatch rejected", upload(doc_o, name="fake.pdf", content=b"this is not a pdf").status_code == 400)
check("empty file rejected", upload(doc_o, content=b"").status_code == 400)
big = b"%PDF" + b"0" * (settings.MAX_UPLOAD_MB * 1024 * 1024)
check("oversize file rejected (413)", upload(doc_o, content=big).status_code == 413)
check("bad category rejected", upload(doc_o, category="Nope").status_code == 400)

r = upload(doc_o, name="../../evil name!.pdf")
check("document created with a clean filename", r.status_code == 200 and r.json()["versions"][0]["file_name"] == "evil name_.pdf", r.text)
d = r.json()
v1 = d["open_version"]
check("SOP numbered, version 1 is a draft", d["doc_number"].startswith("SOP-") and v1["version_no"] == 1 and v1["status"] == "draft")

# ---------- version control & approval workflow ----------
check("draft not visible to other readers' downloads (403)", c.get(f"/api/documents/versions/{v1['id']}/download", headers=proc).status_code == 403)
dl = c.get(f"/api/documents/versions/{v1['id']}/download", headers=doc_o)
check("uploader downloads own draft; bytes intact", dl.status_code == 200 and dl.content == PDF)
check("download is forced as an attachment, never rendered inline", "attachment" in dl.headers.get("content-disposition", "").lower())
import hashlib
check("sha256 recorded matches content", v1["sha256"] == hashlib.sha256(PDF).hexdigest())
check("cannot approve a draft (409)", c.post(f"/api/documents/versions/{v1['id']}/review", headers=qa, json={"decision": "approved"}).status_code == 409)
check("only uploader submits (403)", c.post(f"/api/documents/versions/{v1['id']}/submit", headers=qa).status_code == 403)
check("uploader submits for review", c.post(f"/api/documents/versions/{v1['id']}/submit", headers=doc_o).json()["open_version"]["status"] == "in_review")
nq = c.get("/api/notifications", headers=qa).json()
check("QA is notified of the pending review", any("awaiting review" in i["message"] for i in nq["items"]))
check("reviewer needs docs:approve (403)", c.post(f"/api/documents/versions/{v1['id']}/review", headers=doc_o, json={"decision": "approved"}).status_code == 403)
check("rejection needs a comment", c.post(f"/api/documents/versions/{v1['id']}/review", headers=qa, json={"decision": "rejected"}).status_code == 400)
r = c.post(f"/api/documents/versions/{v1['id']}/review", headers=qa, json={"decision": "approved", "comment": "Looks good"})
check("QA approves -> becomes current version", r.status_code == 200 and r.json()["current_version"]["version_no"] == 1 and r.json()["current_version"]["effective_date"])
check("released version downloadable by any reader", c.get(f"/api/documents/versions/{v1['id']}/download", headers=proc).status_code == 200)

# segregation of duties: QA uploads and cannot approve own
own = upload(qa, title=f"QA own doc {sfx}").json()
c.post(f"/api/documents/versions/{own['open_version']['id']}/submit", headers=qa)
check("cannot approve own upload (403)", c.post(f"/api/documents/versions/{own['open_version']['id']}/review", headers=qa, json={"decision": "approved"}).status_code == 403)

# new version
r = c.post(f"/api/documents/{d['id']}/versions", headers=doc_o, data={"change_summary": "Updated step 4"}, files={"file": ("sop_v2.pdf", io.BytesIO(PDF + b"\n% v2"), "application/pdf")})
check("version 2 uploaded as draft", r.status_code == 200 and r.json()["open_version"]["version_no"] == 2)
v2 = r.json()["open_version"]
check("only one open version at a time (409)", c.post(f"/api/documents/{d['id']}/versions", headers=doc_o, data={"change_summary": "x"}, files={"file": ("a.pdf", io.BytesIO(PDF), "application/pdf")}).status_code == 409)
check("current version stays v1 until v2 approved", c.get("/api/documents", headers=proc, params={"q": d["doc_number"]}).json()[0]["current_version"]["version_no"] == 1)
c.post(f"/api/documents/versions/{v2['id']}/submit", headers=doc_o)
rej = c.post(f"/api/documents/versions/{v2['id']}/review", headers=qa, json={"decision": "rejected", "comment": "Typo in step 4"})
check("rejected version recorded with comment", rej.status_code == 200 and rej.json()["versions"][-1]["status"] == "rejected" and rej.json()["current_version"]["version_no"] == 1)
r = c.post(f"/api/documents/{d['id']}/versions", headers=doc_o, data={"change_summary": "Fixed typo"}, files={"file": ("sop_v3.pdf", io.BytesIO(PDF + b"\n% v3"), "application/pdf")})
v3 = r.json()["open_version"]
c.post(f"/api/documents/versions/{v3['id']}/submit", headers=doc_o)
r = c.post(f"/api/documents/versions/{v3['id']}/review", headers=qa, json={"decision": "approved"}).json()
st = {v["version_no"]: v["status"] for v in r["versions"]}
check("new approval supersedes the old one", r["current_version"]["version_no"] == 3 and st[1] == "superseded" and st[2] == "rejected", str(st))

# restricted documents
rd = upload(doc_o, confidentiality="restricted", title=f"Restricted {sfx}").json()
check("restricted doc hidden from unprivileged readers", all(x["id"] != rd["id"] for x in c.get("/api/documents", headers=proc).json()))
check("restricted doc looks like 404 to them", c.get(f"/api/documents/versions/{rd['open_version']['id']}/download", headers=proc).status_code == 404)
check("restricted doc visible to privileged users", any(x["id"] == rd["id"] for x in c.get("/api/documents", headers=qa).json()))

# ---------- training ----------
check("cannot acknowledge a doc with no approved version (409)", c.post(f"/api/documents/{rd['id']}/acknowledge", headers=qa).status_code == 409)
nt = c.get("/api/notifications", headers=proc).json()
check("employee is told to acknowledge the SOP", any("acknowledgement" in i["message"] for i in nt["items"]))
check("employee acknowledges current SOP version", c.post(f"/api/documents/{d['id']}/acknowledge", headers=proc).status_code == 200)
check("duplicate acknowledgement rejected (409)", c.post(f"/api/documents/{d['id']}/acknowledge", headers=proc).status_code == 409)
check("training recorded for another employee", c.post(f"/api/documents/{d['id']}/training", headers=doc_o, json={"user_id": qa_id, "notes": "Classroom"}).status_code == 200)
ts = c.get(f"/api/documents/{d['id']}/training-status", headers=doc_o).json()
byid = {e["user_id"]: e["trained"] for e in ts["employees"]}
check("training status shows who is trained", byid[proc_id] and byid[qa_id] and not byid[doc_id] and ts["version_no"] == 3)
check("my training history", any(t["document"] == d["doc_number"] and t["version_no"] == 3 for t in c.get("/api/documents/training/me", headers=proc).json()))

# ---------- reports ----------
rl = {x["name"] for x in c.get("/api/reports", headers=proc).json()}
check("report list follows permissions", "procurement" in rl and "inventory" in rl and "employee-activity" not in rl, str(rl))
j = c.get("/api/reports/inventory", headers=proc).json()
check("inventory report JSON", j["columns"][0] == "Code" and len(j["rows"]) >= 1)
x = c.get("/api/reports/procurement", headers=proc, params={"format": "xlsx"})
from openpyxl import load_workbook
wb = load_workbook(io.BytesIO(x.content))
check("Excel export is a real workbook with a header row", x.status_code == 200 and x.content[:2] == b"PK" and wb.active["A1"].value == "PO" and "attachment" in x.headers["content-disposition"])
p = c.get("/api/reports/production", headers=A, params={"format": "pdf"})
check("PDF export is a real PDF", p.status_code == 200 and p.content[:4] == b"%PDF" and p.headers["content-type"] == "application/pdf")
check("report permission enforced (403)", c.get("/api/reports/quality", headers=proc).status_code == 403)
check("activity report needs audit:read (403)", c.get("/api/reports/employee-activity", headers=proc).status_code == 403)
check("traceability report needs batch_id (400)", c.get("/api/reports/traceability", headers=A).status_code == 400)
bid = c.get("/api/stock/batches", headers=A).json()[0]["id"]
tr = c.get("/api/reports/traceability", headers=A, params={"batch_id": bid}).json()
check("traceability report has rows", len(tr["rows"]) >= 1 and tr["rows"][0][0] == "Batch")
check("unknown report 404", c.get("/api/reports/nope", headers=A).status_code == 404)
check("bad format 400", c.get("/api/reports/inventory", headers=A, params={"format": "exe"}).status_code == 400)
act = c.get("/api/reports/employee-activity", headers=A, params={"user_id": doc_id}).json()
check("employee activity report filters by user", len(act["rows"]) >= 1 and all(f"T-docoff{sfx}" in r[1] for r in act["rows"]))
check("report exports are audited", any(a["entity"] == "report" for a in c.get("/api/audit-logs", headers=A, params={"entity": "report"}).json()))

# ---------- audit trail ----------
al = c.get("/api/audit-logs", headers=A, params={"entity": "document"}).json()
check("audit trail names the user", al and al[0]["user_name"] and al[0]["employee_code"])
check("audit trail user filter", all(a["user_id"] == doc_id for a in c.get("/api/audit-logs", headers=A, params={"user_id": doc_id}).json()))
check("audit trail future date filter returns nothing", c.get("/api/audit-logs", headers=A, params={"date_from": "2999-01-01"}).json() == [])
check("audit log has no write endpoints", c.delete("/api/audit-logs", headers=A).status_code in (404, 405) and c.post("/api/audit-logs", headers=A, json={}).status_code in (404, 405))

# ---------- settings ----------
check("setting readable", c.get("/api/settings", headers=proc).json()["near_expiry_days"] >= 1)
check("setting needs setting:write (403)", c.put("/api/settings/near_expiry_days", headers=proc, json={"value": 30}).status_code == 403)
check("setting range enforced", c.put("/api/settings/near_expiry_days", headers=A, json={"value": 99999}).status_code == 400)
check("unknown setting 404", c.put("/api/settings/nope", headers=A, json={"value": 1}).status_code == 404)
c.put("/api/settings/near_expiry_days", headers=A, json={"value": 45})
check("alerts honour the configured window", c.get("/api/stock/alerts", headers=A).json()["window_days"] == 45)
c.put("/api/settings/near_expiry_days", headers=A, json={"value": 90})

# ---------- password change ----------
check("wrong current password rejected", c.post("/api/auth/change-password", headers=proc, json={"current_password": "nope", "new_password": "NewPassw0rd"}).status_code == 400)
check("weak new password rejected", c.post("/api/auth/change-password", headers=proc, json={"current_password": "Passw0rd!", "new_password": "abc"}).status_code == 422)
check("same password rejected", c.post("/api/auth/change-password", headers=proc, json={"current_password": "Passw0rd!", "new_password": "Passw0rd!"}).status_code == 400)
check("password changed", c.post("/api/auth/change-password", headers=proc, json={"current_password": "Passw0rd!", "new_password": "NewPassw0rd"}).status_code == 200)
check("old password no longer works", c.post("/api/auth/login", data={"username": proc_email, "password": "Passw0rd!"}).status_code == 401)
check("new password works", c.post("/api/auth/login", data={"username": proc_email, "password": "NewPassw0rd"}).status_code == 200)

# ---------- lockout ----------
_, victim, _ = mkuser("victim", "Procurement Manager")
for _ in range(settings.LOCKOUT_ATTEMPTS):
    c.post("/api/auth/login", data={"username": victim, "password": "wrong"})
r = c.post("/api/auth/login", data={"username": victim, "password": "Passw0rd!"})
check("account locks after repeated failures (429) even with the right password", r.status_code == 429, r.text)
check("other accounts unaffected", c.post("/api/auth/login", data={"username": proc_email, "password": "NewPassw0rd"}).status_code == 200)
guard.register_success(victim)
check("lock can be cleared (admin/restart)", c.post("/api/auth/login", data={"username": victim, "password": "Passw0rd!"}).status_code == 200)

# ---------- rate limiting & headers ----------
h = c.get("/api/health")
check("security headers present", h.headers.get("x-content-type-options") == "nosniff" and h.headers.get("x-frame-options") == "DENY"
      and h.headers.get("cache-control") == "no-store")
old = settings.RATE_LIMIT_PER_MIN
settings.RATE_LIMIT_PER_MIN = 5
guard._hits.clear()
resps = [c.get("/api/health") for _ in range(10)]
codes = [r.status_code for r in resps]
settings.RATE_LIMIT_PER_MIN = old
guard._hits.clear()
check("rate limiter returns 429 with Retry-After", codes[:5] == [200] * 5 and 429 in codes[5:] and resps[-1].headers.get("retry-after") == "60", str(codes))
print("ALL PASSED")
