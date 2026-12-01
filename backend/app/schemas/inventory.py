from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.schemas import ORM, MaterialOut, SupplierOut


class LocationIn(BaseModel):
    code: str
    description: str | None = None


class LocationOut(ORM, LocationIn):
    id: int
    warehouse_id: int


class WarehouseIn(BaseModel):
    code: str
    name: str


class WarehouseOut(ORM, WarehouseIn):
    id: int
    locations: list[LocationOut]


class POItemIn(BaseModel):
    material_id: int
    quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0, default=0)


class POIn(BaseModel):
    supplier_id: int
    notes: str | None = None
    expected_date: date | None = None
    items: list[POItemIn] = Field(min_length=1)


class POItemOut(ORM):
    id: int
    material: MaterialOut
    quantity: float
    received_qty: float
    unit_price: float


class POOut(ORM):
    id: int
    po_number: str | None
    status: str
    notes: str | None
    expected_date: date | None = None
    supplier: SupplierOut
    created_by: int
    approved_by: int | None
    created_at: datetime
    approved_at: datetime | None
    items: list[POItemOut]


class ReceiptItemIn(BaseModel):
    po_item_id: int
    quantity: float = Field(gt=0)
    supplier_batch_no: str | None = None
    mfg_date: date | None = None
    expiry_date: date
    location_id: int | None = None


class ReceiptIn(BaseModel):
    po_id: int
    warehouse_id: int
    invoice_no: str | None = None
    items: list[ReceiptItemIn] = Field(min_length=1)


class ReceiptOut(ORM):
    id: int
    grn_number: str | None
    po_id: int
    warehouse_id: int
    invoice_no: str | None
    received_at: datetime


class BatchOut(ORM):
    id: int
    batch_number: str | None
    material: MaterialOut
    supplier_batch_no: str | None
    warehouse_id: int
    location_id: int | None
    mfg_date: date | None
    expiry_date: date | None
    quantity: float
    status: str
    parent_batch_id: int | None = None


class AdjustIn(BaseModel):
    quantity_change: float
    reason: str = Field(min_length=3)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(quarantine|released|rejected)$")
    reason: str | None = None


class TxOut(ORM):
    id: int
    batch_id: int
    material_id: int
    type: str
    quantity: float
    reason: str | None
    reference: str | None
    user_id: int | None
    created_at: datetime
