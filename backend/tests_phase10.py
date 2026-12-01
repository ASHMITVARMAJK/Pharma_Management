"""E-mail alerts. A fake SMTP class replaces the network layer, so NOTHING is really sent.
Run from backend/ after `python seed.py`:   python tests_phase10.py
"""
import os
import smtplib
import uuid
from datetime import datetime, timedelta

os.environ["LOGIN_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient

from app import emailer
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import SystemSetting

c = TestClient(app)


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"   -> {extra}"))
    if not cond:
        raise SystemExit(1)


def login(email, pw="Passw0rd!"):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


class FakeSMTP:
    sent, events, fail = [], [], False

    def __init__(self, host, port, timeout=None):
        FakeSMTP.events.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        FakeSMTP.events.append(("starttls",))

    def login(self, user, pw):
        FakeSMTP.events.append(("login", user, pw))

    def send_message(self, msg):
        if FakeSMTP.fail:
            raise smtplib.SMTPRecipientsRefused({"x": (550, b"mailbox unavailable")})
        FakeSMTP.sent.append(msg)


real_smtp, real_ssl = smtplib.SMTP, smtplib.SMTP_SSL
smtplib.SMTP = smtplib.SMTP_SSL = FakeSMTP  # the only network layer the app uses
orig = {k: getattr(settings, k) for k in ("EMAIL_ENABLED", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM",
                                         "SMTP_STARTTLS", "SMTP_SSL", "EMAIL_DIGEST_HOUR", "APP_URL")}
with SessionLocal() as _db:
    _row = _db.get(SystemSetting, "last_digest_date")
    orig_last = _row.value if _row else None

A = login("admin@pharmaerp.com", "Admin@123")
sfx = uuid.uuid4().hex[:6]
roles = {r["name"]: r for r in c.get("/api/roles/detail", headers=A).json()}


def mkrole(name, perms):
    return c.post("/api/roles", headers=A, json={"name": f"{name} {sfx}", "permissions": perms}).json()


def mkuser(tag, role):
    email = f"{tag}{sfx}@pharmaerp.com"
    r = c.post("/api/users", headers=A, json={"employee_code": f"T-{tag}{sfx}", "email": email, "full_name": f"{tag} {sfx}",
                                              "password": "Passw0rd!", "role_ids": [role["id"]]})
    assert r.status_code == 200, r.text
    return login(email), email, r.json()["id"]


inv_role = mkrole("Inv viewer", ["inventory:read", "material:read"])
none_role = mkrole("Nothing alertable", ["user:read"])
inv, inv_email, inv_id = mkuser("invuser", inv_role)
opt, opt_email, opt_id = mkuser("optout", inv_role)
nomail, nomail_email, nomail_id = mkuser("nothing", none_role)

# a material below its reorder level => a deterministic low-stock warning for anyone with inventory:read
cat = c.get("/api/material-categories", headers=A).json()[0]
code = f"LS-{sfx}"
c.post("/api/materials", headers=A, json={"code": code, "name": f"Low stock probe {sfx}", "category_id": cat["id"], "unit": "kg", "reorder_level": 100})

# ---------- disabled by default / permissions ----------
settings.EMAIL_ENABLED = False
st = c.get("/api/email/status", headers=A, params={"limit": 200}).json()
check("e-mail is off unless enabled", st["enabled"] is False and st["configured"] is False)
check("test e-mail refused when not configured (400)", c.post("/api/email/test", headers=A).status_code == 400)
check("digest refused when not configured (400)", c.post("/api/email/send-digest", headers=A).status_code == 400)
check("scheduler does nothing when not configured", emailer.run_if_due() is None and FakeSMTP.sent == [])
for path, method in (("/api/email/status", "get"), ("/api/email/preview", "get"), ("/api/email/test", "post"), ("/api/email/send-digest", "post")):
    check(f"{path} needs setting:write (403)", getattr(c, method)(path, headers=inv).status_code == 403)
check("e-mail endpoints need auth (401)", c.get("/api/email/status").status_code == 401)

# ---------- preferences ----------
check("alerts default to on", c.get("/api/auth/preferences", headers=opt).json()["email_alerts"] is True)
check("user can opt out", c.patch("/api/auth/preferences", headers=opt, json={"email_alerts": False}).json()["email_alerts"] is False)
check("preference persists", c.get("/api/auth/preferences", headers=opt).json()["email_alerts"] is False)
check("preference change is audited", any(a["entity"] == "user_preference" for a in c.get("/api/audit-logs", headers=A, params={"entity": "user_preference"}).json()))

# ---------- alertable filter ----------
sample = [{"severity": "info", "category": "Production", "message": "m", "link": "/x"},
          {"severity": "info", "category": "Approval", "message": "m", "link": "/x"},
          {"severity": "warning", "category": "Low stock", "message": "m", "link": "/x"},
          {"severity": "critical", "category": "Expired stock", "message": "m", "link": "/x"}]
check("FYI-only items are not e-mailed; approvals, warnings and criticals are", [i["category"] for i in emailer.alertable(sample)] == ["Approval", "Low stock", "Expired stock"])

# ---------- configure (fake) SMTP ----------
settings.EMAIL_ENABLED, settings.SMTP_HOST, settings.SMTP_PORT = True, "smtp.fake.test", 587
settings.SMTP_USER, settings.SMTP_PASSWORD, settings.SMTP_FROM = "mailer", "p-secret-123", "PharmaERP <alerts@fake.test>"
settings.SMTP_STARTTLS, settings.SMTP_SSL, settings.APP_URL = True, False, "https://erp.fake.test"
check("status reports configured", c.get("/api/email/status", headers=A).json()["configured"] is True)

# ---------- preview sends nothing ----------
prev = c.get("/api/email/preview", headers=A).json()
by_email = {p["email"]: p for p in prev}
check("preview lists the user with a low-stock item", inv_email in by_email and any(code in i["message"] for i in by_email[inv_email]["items"]))
check("preview excludes opted-out users", opt_email not in by_email)
check("preview excludes users with nothing alertable", nomail_email not in by_email)
check("preview sent nothing", FakeSMTP.sent == [] and FakeSMTP.events == [])

# ---------- test message ----------
r = c.post("/api/email/test", headers=A)
check("test e-mail sent to the admin", r.status_code == 200 and FakeSMTP.sent[-1]["To"] == "admin@pharmaerp.com" and "Test" in FakeSMTP.sent[-1]["Subject"], r.text)
check("SMTP session used STARTTLS then login", [e[0] for e in FakeSMTP.events[:3]] == ["connect", "starttls", "login"] and FakeSMTP.events[2][1:] == ("mailer", "p-secret-123"))
check("From header is the configured sender", FakeSMTP.sent[-1]["From"] == "PharmaERP <alerts@fake.test>")

# ---------- digest ----------
FakeSMTP.sent.clear()
res = c.post("/api/email/send-digest", headers=A).json()
to = {m["To"]: m for m in FakeSMTP.sent}
check("digest result counts match what was sent", res["sent"] == len(FakeSMTP.sent) and res["failed"] == 0 and res["recipients"] == len(prev), str(res))
check("digest goes to the user with alertable items", inv_email in to)
check("digest not sent to opted-out or no-alert users", opt_email not in to and nomail_email not in to)
body = to[inv_email].get_content()
check("digest body names the material, severity, and a deep link", code in body and "[WARNING]" in body and "https://erp.fake.test/inventory" in body, body)
check("digest subject is clear", to[inv_email]["Subject"].startswith("[PharmaERP]") and "need your attention" in to[inv_email]["Subject"])
check("each message has exactly one recipient (no leaking addresses)", all(len(m.get_all("To")) == 1 and not m.get("Cc") and not m.get("Bcc") for m in FakeSMTP.sent))
st = c.get("/api/email/status", headers=A, params={"limit": 200})
check("send log is recorded", any(l["to"] == inv_email and l["status"] == "sent" and l["kind"] == "digest" for l in st.json()["recent"]))
check("SMTP password is never exposed by the API", "p-secret-123" not in st.text)
check("manual digest is audited", any(a["entity"] == "email" for a in c.get("/api/audit-logs", headers=A, params={"entity": "email"}).json()))

# ---------- failures are contained and recorded ----------
FakeSMTP.fail = True
FakeSMTP.sent.clear()
r = c.post("/api/email/send-digest", headers=A)
check("a rejecting mail server does not crash the digest", r.status_code == 200 and r.json()["failed"] >= 1 and r.json()["sent"] == 0, r.text)
st = c.get("/api/email/status", headers=A, params={"limit": 200})
fl = [l for l in st.json()["recent"] if l["status"] == "failed"]
check("failures are logged with a reason (no secrets)", fl and "SMTPRecipientsRefused" in fl[0]["error"] and "p-secret-123" not in st.text)
r = c.post("/api/email/test", headers=A)
check("test e-mail reports failure clearly (502)", r.status_code == 502)
FakeSMTP.fail = False

# ---------- scheduler ----------
today = datetime.now().strftime("%Y-%m-%d")
with SessionLocal() as db:
    row = db.get(SystemSetting, "last_digest_date")
    (setattr(row, "value", (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")) if row else db.add(SystemSetting(key="last_digest_date", value="2000-01-01")))
    db.commit()
settings.EMAIL_DIGEST_HOUR = 24  # hour can never be reached
check("scheduler waits until the configured hour", emailer.run_if_due() is None)
settings.EMAIL_DIGEST_HOUR = 0
FakeSMTP.sent.clear()
first = emailer.run_if_due()
check("scheduler sends the daily digest once the hour is reached", first is not None and first["sent"] >= 1 and inv_email in {m["To"] for m in FakeSMTP.sent}, str(first))
n = len(FakeSMTP.sent)
check("scheduler does not send twice on the same day", emailer.run_if_due() is None and len(FakeSMTP.sent) == n)
with SessionLocal() as db:
    check("today's run is recorded", db.get(SystemSetting, "last_digest_date").value == today)

# ---------- restore ----------
smtplib.SMTP, smtplib.SMTP_SSL = real_smtp, real_ssl
for k, v in orig.items():
    setattr(settings, k, v)
with SessionLocal() as db:
    row = db.get(SystemSetting, "last_digest_date")
    if orig_last is None and row:
        db.delete(row)
    elif row:
        row.value = orig_last
    db.commit()
print("ALL PASSED")
