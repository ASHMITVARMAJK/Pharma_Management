from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import Qty, now


class Recall(Base):
    """A product recall from start to finish.
    status: draft -> pending_approval -> in_progress (approved: affected stock is on recall hold, customers are being worked)
            -> closed (everything accounted for, effectiveness checked).  Also: rejected, cancelled (from draft / pending)."""
    __tablename__ = "recalls"
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    title: Mapped[str] = mapped_column(String(150))
    reason: Mapped[str] = mapped_column(String(1000))
    classification: Mapped[str] = mapped_column(String(3))  # I (serious health risk) | II | III
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    origin_batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    authority_notified_on: Mapped[date | None] = mapped_column(Date)
    authority_reference: Mapped[str | None] = mapped_column(String(100))
    authority_notes: Mapped[str | None] = mapped_column(String(500))
    effectiveness_notes: Mapped[str | None] = mapped_column(String(1000))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))
    origin_batch = relationship("MaterialBatch", lazy="joined")
    batches: Mapped[list["RecallBatch"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="RecallBatch.id")
    customers: Mapped[list["RecallCustomer"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="RecallCustomer.id")
    events: Mapped[list["RecallEvent"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="RecallEvent.id")


class RecallBatch(Base):
    """A batch caught by the recall. role: source (the raw-material lot) | affected (finished batches made from it, or the recalled batch itself).
    disposition of the stock we hold: pending -> destroyed | held (kept under hold for investigation) | requalify (back to quarantine for QC re-test)."""
    __tablename__ = "recall_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_id: Mapped[int] = mapped_column(ForeignKey("recalls.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    status_before: Mapped[str | None] = mapped_column(String(20))
    qty_at_start: Mapped[float] = mapped_column(Qty(), default=0)
    disposition: Mapped[str] = mapped_column(String(12), default="pending")
    disposition_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    disposition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disposition_note: Mapped[str | None] = mapped_column(String(300))
    batch = relationship("MaterialBatch", lazy="joined")


class RecallCustomer(Base):
    """One customer / distributor that received recalled product. status: pending -> notified -> acknowledged -> accounted
    (accounted = every shipment to them is fully accounted for)."""
    __tablename__ = "recall_customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_id: Mapped[int] = mapped_column(ForeignKey("recalls.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    status: Mapped[str] = mapped_column(String(14), default="pending")
    notify_method: Mapped[str | None] = mapped_column(String(15))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    notify_note: Mapped[str | None] = mapped_column(String(300))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer = relationship("Customer", lazy="joined")
    shipments: Mapped[list["RecallShipment"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="RecallShipment.id")


class RecallShipment(Base):
    """What one customer received of one recalled batch, and what has come back since.
    outstanding = shipped - returned - destroyed (at the customer) - unrecoverable (used / sold on; needs a note)."""
    __tablename__ = "recall_shipments"
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_customer_id: Mapped[int] = mapped_column(ForeignKey("recall_customers.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"))
    shipped_qty: Mapped[float] = mapped_column(Qty())
    dispatch_numbers: Mapped[str | None] = mapped_column(String(300))
    returned_qty: Mapped[float] = mapped_column(Qty(), default=0)
    destroyed_qty: Mapped[float] = mapped_column(Qty(), default=0)
    unrecoverable_qty: Mapped[float] = mapped_column(Qty(), default=0)
    note: Mapped[str | None] = mapped_column(String(300))
    batch = relationship("MaterialBatch", lazy="joined")


class RecallEvent(Base):
    """Append-only timeline of the recall."""
    __tablename__ = "recall_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_id: Mapped[int] = mapped_column(ForeignKey("recalls.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
