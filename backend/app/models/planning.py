from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import Qty, now


class Requisition(Base):
    """Purchase requisition raised by a department.
    status: draft -> pending_approval -> approved | rejected -> converted (a PO was created); cancelled from draft/pending/approved"""
    __tablename__ = "requisitions"
    id: Mapped[int] = mapped_column(primary_key=True)
    pr_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    needed_by: Mapped[date | None] = mapped_column(Date)
    justification: Mapped[str | None] = mapped_column(String(500))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_comment: Mapped[str | None] = mapped_column(String(300))
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    department = relationship("Department", lazy="joined")
    items: Mapped[list["RequisitionItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class RequisitionItem(Base):
    __tablename__ = "requisition_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    requisition_id: Mapped[int] = mapped_column(ForeignKey("requisitions.id"))
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    quantity: Mapped[float] = mapped_column(Qty())
    material = relationship("Material", lazy="joined")


class ProductionPlan(Base):
    """A planned production run, before a manufacturing order exists.
    status: draft -> approved -> ordered (a manufacturing order was created from it); cancelled from draft/approved"""
    __tablename__ = "production_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    planned_qty: Mapped[float] = mapped_column(Qty())
    planned_start: Mapped[date] = mapped_column(Date)
    planned_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), index=True)
    notes: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    mo_id: Mapped[int | None] = mapped_column(ForeignKey("manufacturing_orders.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    product = relationship("Material", lazy="joined")
    department = relationship("Department", lazy="joined")
    order = relationship("ManufacturingOrder", lazy="joined")


class SupplierDocument(Base):
    """Licence, GMP certificate, quality agreement, audit report... attached to a supplier. Never deleted."""
    __tablename__ = "supplier_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    reference_no: Mapped[str | None] = mapped_column(String(80))
    issued_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(80))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Qualification(Base):
    """An employee's qualification / certification / authorisation. kind: Education | Certification | Authorisation | Skill"""
    __tablename__ = "qualifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    issuing_body: Mapped[str | None] = mapped_column(String(150))
    reference_no: Mapped[str | None] = mapped_column(String(80))
    obtained_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    notes: Mapped[str | None] = mapped_column(String(300))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
