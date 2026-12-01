from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import Qty, now


class Formulation(Base):
    """Bill of materials for one finished product at a given batch_size. status: draft -> approved -> obsolete"""
    __tablename__ = "formulations"
    __table_args__ = (UniqueConstraint("product_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    version: Mapped[int] = mapped_column(default=1)
    batch_size: Mapped[float] = mapped_column(Qty())  # units of finished product the item quantities make
    status: Mapped[str] = mapped_column(String(10), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    product = relationship("Material", lazy="joined")
    items: Mapped[list["FormulationItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class FormulationItem(Base):
    __tablename__ = "formulation_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    formulation_id: Mapped[int] = mapped_column(ForeignKey("formulations.id"))
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    quantity: Mapped[float] = mapped_column(Qty())
    material = relationship("Material", lazy="joined")


class ManufacturingOrder(Base):
    """status: planned -> authorized (materials reserved) -> in_progress -> completed; cancelled from planned/authorized"""
    __tablename__ = "manufacturing_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    mo_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    formulation_id: Mapped[int] = mapped_column(ForeignKey("formulations.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    planned_qty: Mapped[float] = mapped_column(Qty())
    planned_start: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(15), default="planned", index=True)
    quantity_produced: Mapped[float | None] = mapped_column(Qty())
    quantity_rejected: Mapped[float] = mapped_column(Qty(), default=0)
    quantity_reworked: Mapped[float] = mapped_column(Qty(), default=0)
    rework_returned_qty: Mapped[float] = mapped_column(Qty(), default=0)  # part of quantity_reworked already back in stock
    output_batch_id: Mapped[int | None] = mapped_column(ForeignKey("material_batches.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    authorized_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))
    product = relationship("Material", lazy="joined")
    formulation = relationship("Formulation", lazy="joined")
    allocations: Mapped[list["MaterialAllocation"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    stages: Mapped[list["ProductionStage"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ProductionStage.sequence")

    @property
    def requirements(self):
        f = self.formulation
        scale = self.planned_qty / f.batch_size
        return [{"material_id": i.material_id, "code": i.material.code, "name": i.material.name,
                 "unit": i.material.unit, "required": round(i.quantity * scale, 6)} for i in f.items]


class MaterialAllocation(Base):
    """Raw-material batch quantity reserved (and later consumed) by a manufacturing order. This is also the
    consumption record used for traceability."""
    __tablename__ = "material_allocations"
    id: Mapped[int] = mapped_column(primary_key=True)
    mo_id: Mapped[int] = mapped_column(ForeignKey("manufacturing_orders.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    quantity: Mapped[float] = mapped_column(Qty())
    consumed_qty: Mapped[float | None] = mapped_column(Qty())
    batch = relationship("MaterialBatch", lazy="joined")


class ProductionStage(Base):
    """status: pending -> in_progress -> done (strictly in sequence)"""
    __tablename__ = "production_stages"
    id: Mapped[int] = mapped_column(primary_key=True)
    mo_id: Mapped[int] = mapped_column(ForeignKey("manufacturing_orders.id"), index=True)
    sequence: Mapped[int]
    name: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(String(300))
