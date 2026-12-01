from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.inventory import now


class ElectronicSignature(Base):
    """One signature by one person on one record. Append-only (no update / delete anywhere in the application) and chained:
    signature_hash = SHA-256(prev_hash + the signed facts), so altering or removing any row breaks every later hash.
    content_hash is a digest of the record's content at signing time, binding the signature to exactly what was signed.
    The signer's name / code / role are copied here so the signature stays readable if the user record changes later."""
    __tablename__ = "electronic_signatures"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    signer_name: Mapped[str] = mapped_column(String(150))
    employee_code: Mapped[str] = mapped_column(String(30))
    designation: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(100))
    meaning: Mapped[str] = mapped_column(String(150))          # what the signature stands for, e.g. "Approved for release"
    entity_type: Mapped[str] = mapped_column(String(30), index=True)
    entity_id: Mapped[int] = mapped_column(index=True)
    entity_label: Mapped[str | None] = mapped_column(String(80))
    comment: Mapped[str | None] = mapped_column(String(300))
    content_hash: Mapped[str] = mapped_column(String(64))
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    prev_hash: Mapped[str] = mapped_column(String(64))
    signature_hash: Mapped[str] = mapped_column(String(64), unique=True)
