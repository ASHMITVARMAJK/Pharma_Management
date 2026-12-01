from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import now


class QualityTestTemplate(Base):
    """stage: incoming | in_process | finished. material_id optional = template specific to one material."""
    __tablename__ = "quality_test_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    stage: Mapped[str] = mapped_column(String(20))
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    parameters: Mapped[list["QualityTestParameter"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="QualityTestParameter.id")


class QualityTestParameter(Base):
    """kind: numeric (checked against min/max inclusive) | passfail"""
    __tablename__ = "quality_test_parameters"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("quality_test_templates.id"))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10), default="numeric")
    unit: Mapped[str | None] = mapped_column(String(20))
    min_value: Mapped[float | None] = mapped_column(Float)
    max_value: Mapped[float | None] = mapped_column(Float)


class Inspection(Base):
    """status: pending (awaiting results) -> tested (all parameters recorded) -> approved | rejected"""
    __tablename__ = "inspections"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    stage: Mapped[str] = mapped_column(String(20))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("material_batches.id"), index=True)
    mo_id: Mapped[int | None] = mapped_column(ForeignKey("manufacturing_orders.id"), index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("quality_test_templates.id"))
    status: Mapped[str] = mapped_column(String(15), default="pending", index=True)
    inspector_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    remarks: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    template = relationship("QualityTestTemplate", lazy="joined")
    batch = relationship("MaterialBatch", lazy="joined")
    results: Mapped[list["InspectionResult"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class InspectionResult(Base):
    __tablename__ = "inspection_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"), index=True)
    parameter_id: Mapped[int] = mapped_column(ForeignKey("quality_test_parameters.id"))
    value: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool] = mapped_column(Boolean)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    parameter = relationship("QualityTestParameter", lazy="joined")


class Deviation(Base):
    """severity: minor | major | critical. status: open -> investigating -> closed"""
    __tablename__ = "deviations"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(30), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000))
    severity: Mapped[str] = mapped_column(String(10), default="minor")
    status: Mapped[str] = mapped_column(String(15), default="open", index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("material_batches.id"))
    root_cause: Mapped[str | None] = mapped_column(String(1000))
    raised_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    capas: Mapped[list["Capa"]] = relationship(lazy="selectin")


class Capa(Base):
    """kind: corrective | preventive. status: open -> done -> verified"""
    __tablename__ = "capas"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(30), unique=True)
    deviation_id: Mapped[int] = mapped_column(ForeignKey("deviations.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="corrective")
    action: Mapped[str] = mapped_column(String(500))
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="open")
    completion_notes: Mapped[str | None] = mapped_column(String(500))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
