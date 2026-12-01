from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import Qty, now


class ApprovalWorkflow(Base):
    """The configured approval chain for one kind of record (one row per entity_type).
    steps = [{seq, name, permission|None, role_id|None, role_name|None, min_approvals, scope: any|department, min_amount|None}]"""
    __tablename__ = "approval_workflows"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30), unique=True)
    steps: Mapped[list] = mapped_column(JSON)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ApprovalRequest(Base):
    """One approval round for one record. The steps are copied from the workflow when the round starts, so editing the
    workflow later never changes a round that is already under way. status: pending | approved | rejected | cancelled"""
    __tablename__ = "approval_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30), index=True)
    entity_id: Mapped[int] = mapped_column(index=True)
    steps: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    started_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # who created the record being approved
    amount: Mapped[float | None] = mapped_column(Qty())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actions: Mapped[list["ApprovalAction"]] = relationship(lazy="selectin", order_by="ApprovalAction.id", cascade="all, delete-orphan")


class ApprovalAction(Base):
    """Append-only: one approval or rejection by one person at one step."""
    __tablename__ = "approval_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("approval_requests.id"), index=True)
    step_seq: Mapped[int]
    step_name: Mapped[str] = mapped_column(String(80))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(10))  # approve | reject
    comment: Mapped[str | None] = mapped_column(String(300))
    signature_id: Mapped[int | None] = mapped_column(ForeignKey("electronic_signatures.id"))  # set when the step required a signature
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
