from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import Qty, now


class Customer(Base):
    """Distributors and direct customers. kind: distributor | customer"""
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(15), default="distributor")
    contact_person: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(String(300))
    license_no: Mapped[str | None] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class DispatchOrder(Base):
    """status: allocated (stock reserved) -> dispatched (stock deducted) -> delivered; or cancelled (from allocated)."""
    __tablename__ = "dispatch_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    status: Mapped[str] = mapped_column(String(15), default="allocated", index=True)
    notes: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    dispatched_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer = relationship("Customer", lazy="joined")
    items: Mapped[list["DispatchItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class DispatchItem(Base):
    __tablename__ = "dispatch_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_id: Mapped[int] = mapped_column(ForeignKey("dispatch_orders.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    quantity: Mapped[float] = mapped_column(Qty())
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # picked batch confirmed by scanning its label
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    batch = relationship("MaterialBatch", lazy="joined")


class StockTransfer(Base):
    """Move between warehouses / storage locations. Whole batch (quantity NULL or equal to the batch) or a partial
    quantity, in which case the moved part becomes a new child batch (new_batch_id) and batch_id is the source."""
    __tablename__ = "stock_transfers"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    quantity: Mapped[float | None] = mapped_column(Qty())
    new_batch_id: Mapped[int | None] = mapped_column(ForeignKey("material_batches.id"))
    from_warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    from_location_id: Mapped[int | None] = mapped_column(ForeignKey("storage_locations.id"))
    to_warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    to_location_id: Mapped[int | None] = mapped_column(ForeignKey("storage_locations.id"))
    reason: Mapped[str | None] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
