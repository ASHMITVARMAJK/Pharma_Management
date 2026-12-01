from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.inventory import BatchOut
from app.schemas.schemas import ORM


class CustomerIn(BaseModel):
    code: str
    name: str
    kind: str = Field(default="distributor", pattern="^(distributor|customer)$")
    contact_person: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    license_no: str | None = None
    is_active: bool = True


class CustomerOut(ORM, CustomerIn):
    id: int


class DispatchLineIn(BaseModel):
    material_id: int
    quantity: float = Field(gt=0)


class DispatchIn(BaseModel):
    customer_id: int
    notes: str | None = None
    min_days_to_expiry: int = Field(default=0, ge=0)  # only allocate stock with at least this much shelf life left
    items: list[DispatchLineIn] = Field(min_length=1)


class DispatchItemOut(ORM):
    id: int
    material_id: int
    quantity: float
    batch: BatchOut
    verified_at: datetime | None = None
    verified_by: int | None = None


class ScanIn(BaseModel):
    code: str = Field(min_length=1, max_length=80)


class DispatchOut(ORM):
    id: int
    dispatch_number: str | None
    status: str
    notes: str | None
    customer: CustomerOut
    created_by: int
    dispatched_by: int | None
    created_at: datetime
    dispatched_at: datetime | None
    delivered_at: datetime | None
    items: list[DispatchItemOut]


class TransferIn(BaseModel):
    batch_id: int
    to_warehouse_id: int
    to_location_id: int | None = None
    reason: str | None = None
    quantity: float | None = Field(default=None, gt=0)  # omit = whole batch; less than the batch = split off a new batch


class TransferOut(ORM):
    id: int
    batch_id: int
    from_warehouse_id: int
    from_location_id: int | None
    to_warehouse_id: int
    to_location_id: int | None
    reason: str | None
    quantity: float | None = None
    new_batch_id: int | None = None
    user_id: int
    created_at: datetime
