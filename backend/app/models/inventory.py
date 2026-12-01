from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def now():
    return datetime.now(timezone.utc)


def Qty():
    return Numeric(14, 3, asdecimal=False)


class Warehouse(Base):
    __tablename__ = "warehouses"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    locations: Mapped[list["StorageLocation"]] = relationship(lazy="selectin")


class StorageLocation(Base):
    __tablename__ = "storage_locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    code: Mapped[str] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(String(200))


class PurchaseOrder(Base):
    """status: draft -> pending_approval -> approved|rejected -> partially_received -> received; or cancelled"""
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    status: Mapped[str] = mapped_column(String(25), default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(String(500))
    expected_date: Mapped[date | None] = mapped_column(Date)  # promised delivery date (drives supplier on-time score)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    supplier = relationship("Supplier", lazy="joined")
    items: Mapped[list["PurchaseOrderItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    quantity: Mapped[float] = mapped_column(Qty())
    received_qty: Mapped[float] = mapped_column(Qty(), default=0)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2, asdecimal=False), default=0)
    material = relationship("Material", lazy="joined")


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    invoice_no: Mapped[str | None] = mapped_column(String(60))
    received_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MaterialBatch(Base):
    """A received lot. Stock is tracked per batch. status: quarantine | released | rejected"""
    __tablename__ = "material_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_number: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    supplier_batch_no: Mapped[str | None] = mapped_column(String(60))
    grn_id: Mapped[int | None] = mapped_column(ForeignKey("goods_receipts.id"))
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("storage_locations.id"))
    mfg_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    quantity: Mapped[float] = mapped_column(Qty(), default=0)
    status: Mapped[str] = mapped_column(String(20), default="quarantine", index=True)
    # Set when this batch was split off another batch (partial transfer) or created by returning reworked product.
    # Splits and rework returns stay in the same "lot family" for traceability and recalls.
    parent_batch_id: Mapped[int | None] = mapped_column(ForeignKey("material_batches.id"), index=True)
    material = relationship("Material", lazy="joined")


class InventoryTransaction(Base):
    """Append-only stock ledger. quantity is signed. type: receipt | issue | adjustment | status_change"""
    __tablename__ = "inventory_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("material_batches.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    type: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[float] = mapped_column(Qty())
    reason: Mapped[str | None] = mapped_column(String(300))
    reference: Mapped[str | None] = mapped_column(String(60))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
