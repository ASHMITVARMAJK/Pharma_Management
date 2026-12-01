from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import audit, current_user, require
from app.api.routes import commit
from app.core.security import hash_password, validate_password, verify_password
from app.db.session import get_db
from app.models import (
    Capa, Deviation, Document, DocumentVersion, DispatchOrder, Formulation, Inspection, ManufacturingOrder, Material,
    EmailLog, MaterialBatch, PurchaseOrder, SystemSetting, TrainingRecord, User, UserPreference,
)
from app import emailer
from app.core.config import settings
from app.notify import build_notifications
from app.services import DEFAULT_SETTINGS, get_setting_int

router = APIRouter(prefix="/api", tags=["system"])


# ---------- Settings (business rules for alerts) ----------
SETTING_LIMITS = {"near_expiry_days": (1, 730), "require_scan_on_dispatch": (0, 1), "esign_inspections": (0, 1), "esign_documents": (0, 1),
                  "esign_training": (0, 1), "esign_recalls": (0, 1)}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return {k: get_setting_int(db, k) for k in DEFAULT_SETTINGS}


class SettingIn(BaseModel):
    value: int


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, db: Session = Depends(get_db), u: User = Depends(require("setting:write"))):
    if key not in SETTING_LIMITS:
        raise HTTPException(404, "Unknown setting")
    lo, hi = SETTING_LIMITS[key]
    if not lo <= body.value <= hi:
        raise HTTPException(400, f"{key} must be between {lo} and {hi}")
    old = get_setting_int(db, key)
    row = db.get(SystemSetting, key)
    if row:
        row.value = str(body.value)
    else:
        db.add(SystemSetting(key=key, value=str(body.value)))
    audit(db, u, "update", "system_setting", key, old={"value": old}, new={"value": body.value})
    commit(db)
    return {key: body.value}


# ---------- Password change ----------
class PasswordChange(BaseModel):
    current_password: str
    new_password: str

    _pw = field_validator("new_password")(lambda cls, v: validate_password(v))


@router.post("/auth/change-password")
def change_password(body: PasswordChange, db: Session = Depends(get_db), u: User = Depends(current_user)):
    if not verify_password(body.current_password, u.hashed_password):
        raise HTTPException(400, "Current password is incorrect")
    if body.current_password == body.new_password:
        raise HTTPException(400, "New password must differ from the current one")
    u.hashed_password = hash_password(body.new_password)
    audit(db, u, "update", "user_password", u.id)
    commit(db)
    return {"ok": True}


# ---------- Notifications (computed from live data and the viewer's permissions) ----------
@router.get("/notifications")
def notifications(db: Session = Depends(get_db), u: User = Depends(current_user)):
    return build_notifications(db, u)


# ---------- E-mail alerts ----------
class PrefsIn(BaseModel):
    email_alerts: bool


@router.get("/auth/preferences")
def get_preferences(db: Session = Depends(get_db), u: User = Depends(current_user)):
    return {"email_alerts": emailer.wants_alerts(db, u.id), "email_configured": emailer.is_configured()}


@router.patch("/auth/preferences")
def set_preferences(body: PrefsIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    pref = db.get(UserPreference, u.id)
    old = pref.email_alerts if pref else True
    if pref:
        pref.email_alerts = body.email_alerts
    else:
        db.add(UserPreference(user_id=u.id, email_alerts=body.email_alerts))
    audit(db, u, "update", "user_preference", u.id, old={"email_alerts": old}, new={"email_alerts": body.email_alerts})
    commit(db)
    return {"email_alerts": body.email_alerts, "email_configured": emailer.is_configured()}


@router.get("/email/status")
def email_status(limit: int = 20, db: Session = Depends(get_db), _: User = Depends(require("setting:write"))):
    last = db.get(SystemSetting, "last_digest_date")
    logs = db.scalars(select(EmailLog).order_by(EmailLog.id.desc()).limit(max(1, min(limit, 200)))).all()
    return {"enabled": settings.EMAIL_ENABLED, "configured": emailer.is_configured(), "smtp_host": settings.SMTP_HOST or None,
            "from": settings.SMTP_FROM or None, "digest_hour": settings.EMAIL_DIGEST_HOUR, "last_digest_date": last.value if last else None,
            "recent": [{"to": l.to_address, "subject": l.subject, "kind": l.kind, "status": l.status, "items": l.items,
                        "error": l.error, "at": l.created_at} for l in logs]}


@router.get("/email/preview")
def email_preview(db: Session = Depends(get_db), _: User = Depends(require("setting:write"))):
    """Who would receive a digest right now, and what it would contain. Sends nothing."""
    return emailer.preview_digest(db)


def _need_email():
    if not emailer.is_configured():
        raise HTTPException(400, "E-mail is not enabled/configured. Set EMAIL_ENABLED=true, SMTP_HOST and SMTP_FROM, then restart.")


@router.post("/email/test")
def email_test(db: Session = Depends(get_db), u: User = Depends(require("setting:write"))):
    _need_email()
    ok = emailer.send_mail(db, u, "[PharmaERP] Test message", "If you can read this, e-mail alerts are working.", "test")
    audit(db, u, "email_test", "email", u.id, new={"ok": ok})
    commit(db)
    if not ok:
        raise HTTPException(502, "The mail server rejected or could not be reached – see the log under E-mail status")
    return {"sent_to": u.email}


@router.post("/email/send-digest")
def email_send_digest(db: Session = Depends(get_db), u: User = Depends(require("setting:write"))):
    _need_email()
    result = emailer.run_digest(db)
    audit(db, u, "email_digest", "email", "manual", new=result)
    commit(db)
    return result
