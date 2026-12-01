from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.db.session import get_db
from app.models import AuditLog, User

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def current_user(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> User:
    sub = decode_token(token)
    user = db.scalar(select(User).where(User.id == int(sub))) if sub else None
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or inactive account")
    return user


def require(permission: str):
    """RBAC dependency: superusers pass; others need the permission via a role."""
    def checker(user: User = Depends(current_user)) -> User:
        if not user.is_superuser and permission not in user.permission_codes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {permission}")
        return user
    return checker


def audit(db: Session, user: User | None, action: str, entity: str, entity_id, old=None, new=None):
    db.add(AuditLog(user_id=user.id if user else None, action=action, entity=entity,
                    entity_id=str(entity_id), old_values=old, new_values=new))


def snapshot(obj, fields) -> dict:
    return {f: (str(getattr(obj, f)) if getattr(obj, f) is not None else None) for f in fields}


ADMIN_ROLES = {"Super Administrator", "Company Administrator"}


def assert_can_grant(actor: User, permission_codes: set[str]):
    """Non-superusers may only hand out permissions they hold themselves (no privilege escalation)."""
    if actor.is_superuser:
        return
    extra = permission_codes - actor.permission_codes
    if extra:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "You cannot grant permissions you do not have: " + ", ".join(sorted(extra)))
