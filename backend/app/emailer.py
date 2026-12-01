"""E-mail alerts: a daily digest of what needs each person's attention, plus a test message.

Safe by default: nothing is sent unless EMAIL_ENABLED=true and SMTP is configured. `preview_digest` shows exactly
who would get what without sending anything. Every attempt is recorded in email_logs. The scheduler is in-process,
so run a single backend instance (otherwise each instance would send its own digest)."""
import logging
import smtplib
import threading
import time
from datetime import datetime, timezone
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import EmailLog, SystemSetting, User, UserPreference
from app.notify import build_notifications

log = logging.getLogger("pharma.email")
MAX_ITEMS = 50


def is_configured() -> bool:
    return bool(settings.EMAIL_ENABLED and settings.SMTP_HOST and settings.SMTP_FROM)


def wants_alerts(db: Session, user_id: int) -> bool:
    pref = db.get(UserPreference, user_id)
    return True if pref is None else pref.email_alerts


def alertable(items: list[dict]) -> list[dict]:
    """Only what warrants an e-mail: warnings/critical and approvals waiting on the person (not 'FYI' status counts)."""
    return [i for i in items if i["severity"] in ("critical", "warning") or i["category"] == "Approval"][:MAX_ITEMS]


def compose(user: User, items: list[dict]) -> tuple[str, str]:
    crit = sum(i["severity"] == "critical" for i in items)
    subject = f"[PharmaERP] {len(items)} item(s) need your attention" + (f" – {crit} critical" if crit else "")
    base = settings.APP_URL.rstrip("/")
    lines = [f"Hello {user.full_name},", "", "These items need attention in PharmaERP:", ""]
    for i in items:
        lines.append(f"- [{i['severity'].upper()}] {i['category']}: {i['message']}")
        lines.append(f"  {base}{i['link']}")
    lines += ["", "You receive this because e-mail alerts are on for your account. You can turn them off under My account.",
              "This is an automated message; do not reply."]
    return subject, "\n".join(lines)


def _send(msg: EmailMessage):
    cls = smtplib.SMTP_SSL if settings.SMTP_SSL else smtplib.SMTP
    with cls(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as s:
        if settings.SMTP_STARTTLS and not settings.SMTP_SSL:
            s.starttls()
        if settings.SMTP_USER:
            s.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        s.send_message(msg)


def send_mail(db: Session, user: User, subject: str, body: str, kind: str, n_items: int = 0) -> bool:
    """Send one message and record the outcome. Never raises; the password is never logged."""
    status, error = "sent", None
    try:
        msg = EmailMessage()  # rejects header-injection (newlines) in header values
        msg["From"], msg["To"], msg["Subject"] = settings.SMTP_FROM, user.email, subject
        msg.set_content(body)
        _send(msg)
    except Exception as e:  # network/auth/refused: record and carry on with the next person
        status, error = "failed", f"{type(e).__name__}: {e}"[:300]
        log.warning("E-mail to user %s failed: %s", user.id, error)
    db.add(EmailLog(user_id=user.id, to_address=user.email, subject=subject[:200], kind=kind, status=status,
                    items=n_items, error=error))
    db.commit()
    return status == "sent"


def preview_digest(db: Session) -> list[dict]:
    """Who would get a digest right now, and with which items. Sends nothing."""
    out = []
    for u in db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name)):
        if not wants_alerts(db, u.id):
            continue
        items = alertable(build_notifications(db, u)["items"])
        if items:
            out.append({"user_id": u.id, "name": u.full_name, "email": u.email, "items": items})
    return out


def run_digest(db: Session) -> dict:
    if not is_configured():
        raise RuntimeError("E-mail is not enabled/configured (EMAIL_ENABLED, SMTP_HOST, SMTP_FROM)")
    sent = failed = 0
    for entry in preview_digest(db):
        u = db.get(User, entry["user_id"])
        subject, body = compose(u, entry["items"])
        if send_mail(db, u, subject, body, "digest", len(entry["items"])):
            sent += 1
        else:
            failed += 1
    return {"recipients": sent + failed, "sent": sent, "failed": failed}


# ---------- scheduler ----------
def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def due_now(db: Session, now: datetime | None = None) -> bool:
    now = now or datetime.now()
    row = db.get(SystemSetting, "last_digest_date")
    return is_configured() and now.hour >= settings.EMAIL_DIGEST_HOUR and (row is None or row.value != now.strftime("%Y-%m-%d"))


def run_if_due() -> dict | None:
    with SessionLocal() as db:
        if not due_now(db):
            return None
        row = db.get(SystemSetting, "last_digest_date")
        if row:  # claim today's run first so a crash/restart mid-run cannot send everything twice
            row.value = _today()
        else:
            db.add(SystemSetting(key="last_digest_date", value=_today()))
        db.commit()
        result = run_digest(db)
        log.info("Daily e-mail digest: %s", result)
        return result


_stop = threading.Event()


def start_scheduler():
    if not is_configured():
        log.info("E-mail alerts disabled or not configured; scheduler not started")
        return

    def loop():
        while not _stop.wait(60):
            try:
                run_if_due()
            except Exception:
                log.exception("Digest scheduler error")

    threading.Thread(target=loop, name="digest-scheduler", daemon=True).start()
    log.info("E-mail digest scheduler started (daily from %02d:00 local time)", settings.EMAIL_DIGEST_HOUR)


def stop_scheduler():
    _stop.set()
