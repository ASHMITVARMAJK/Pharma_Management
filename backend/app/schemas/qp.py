from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.inventory import BatchOut
from app.schemas.schemas import ORM, MaterialOut


# ---------- Quality ----------
class ParamIn(BaseModel):
    name: str
    kind: str = Field(default="numeric", pattern="^(numeric|passfail)$")
    unit: str | None = None
    min_value: float | None = None
    max_value: float | None = None


class ParamOut(ORM, ParamIn):
    id: int


class TemplateIn(BaseModel):
    name: str
    stage: str = Field(pattern="^(incoming|in_process|finished)$")
    material_id: int | None = None
    parameters: list[ParamIn] = Field(min_length=1)


class TemplateOut(ORM):
    id: int
    name: str
    stage: str
    material_id: int | None
    is_active: bool
    parameters: list[ParamOut]


class InspectionIn(BaseModel):
    template_id: int
    batch_id: int | None = None
    mo_id: int | None = None


class ResultIn(BaseModel):
    parameter_id: int
    value: float | None = None
    passed: bool | None = None


class ResultOut(ORM):
    id: int
    parameter: ParamOut
    value: float | None
    passed: bool


class InspectionOut(ORM):
    id: int
    inspection_number: str | None
    stage: str
    batch: BatchOut | None
    mo_id: int | None
    template: TemplateOut
    status: str
    inspector_id: int
    decided_by: int | None
    decided_at: datetime | None
    remarks: str | None
    created_at: datetime
    results: list[ResultOut]


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    remarks: str | None = None
    password: str | None = Field(default=None, max_length=200)  # electronic signature (required when the policy is on)


class CapaIn(BaseModel):
    kind: str = Field(default="corrective", pattern="^(corrective|preventive)$")
    action: str
    owner_id: int | None = None
    due_date: date | None = None


class CapaOut(ORM):
    id: int
    number: str | None
    deviation_id: int
    kind: str
    action: str
    owner_id: int | None
    due_date: date | None
    status: str
    completion_notes: str | None


class DeviationIn(BaseModel):
    title: str
    description: str | None = None
    severity: str = Field(default="minor", pattern="^(minor|major|critical)$")
    batch_id: int | None = None


class DeviationUpdate(BaseModel):
    status: str = Field(pattern="^(investigating|closed)$")
    root_cause: str | None = None


class DeviationOut(ORM):
    id: int
    number: str | None
    title: str
    description: str | None
    severity: str
    status: str
    batch_id: int | None
    root_cause: str | None
    raised_by: int
    created_at: datetime
    closed_at: datetime | None
    capas: list[CapaOut]


class CapaComplete(BaseModel):
    completion_notes: str = Field(min_length=3)


# ---------- Production ----------
class FormItemIn(BaseModel):
    material_id: int
    quantity: float = Field(gt=0)


class FormulationIn(BaseModel):
    product_id: int
    batch_size: float = Field(gt=0)
    items: list[FormItemIn] = Field(min_length=1)


class FormItemOut(ORM):
    id: int
    material: MaterialOut
    quantity: float


class FormulationOut(ORM):
    id: int
    product: MaterialOut
    version: int
    batch_size: float
    status: str
    created_by: int
    approved_by: int | None
    items: list[FormItemOut]


class MOIn(BaseModel):
    formulation_id: int
    planned_qty: float = Field(gt=0)
    planned_start: date | None = None
    notes: str | None = None


class AllocationOut(ORM):
    id: int
    batch: BatchOut
    quantity: float
    consumed_qty: float | None


class StageOut(ORM):
    id: int
    sequence: int
    name: str
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    notes: str | None


class MOOut(ORM):
    id: int
    mo_number: str | None
    formulation_id: int
    product: MaterialOut
    planned_qty: float
    planned_start: date | None
    status: str
    quantity_produced: float | None
    quantity_rejected: float
    quantity_reworked: float
    rework_returned_qty: float = 0
    output_batch_id: int | None
    created_by: int
    authorized_by: int | None
    created_at: datetime
    completed_at: datetime | None
    notes: str | None
    requirements: list[dict]
    allocations: list[AllocationOut]
    stages: list[StageOut]


class StageAction(BaseModel):
    notes: str | None = None


class ConsumptionIn(BaseModel):
    allocation_id: int
    quantity: float = Field(ge=0)


class ReworkReturnIn(BaseModel):
    quantity: float = Field(gt=0)
    warehouse_id: int
    location_id: int | None = None
    notes: str | None = Field(default=None, max_length=200)


class CompleteIn(BaseModel):
    quantity_produced: float = Field(gt=0)
    quantity_rejected: float = Field(ge=0, default=0)
    quantity_reworked: float = Field(ge=0, default=0)
    mfg_date: date
    expiry_date: date | None = None
    warehouse_id: int
    location_id: int | None = None
    consumption: list[ConsumptionIn] = []
