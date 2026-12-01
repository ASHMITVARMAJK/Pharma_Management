from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from app.core.security import validate_password


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DepartmentIn(BaseModel):
    name: str
    description: str | None = None


class DepartmentOut(ORM, DepartmentIn):
    id: int


class RoleOut(ORM):
    id: int
    name: str


class UserIn(BaseModel):
    employee_code: str
    email: EmailStr
    full_name: str
    designation: str | None = None
    password: str
    department_id: int | None = None
    role_ids: list[int] = []

    _pw = field_validator("password")(lambda cls, v: validate_password(v))


class UserUpdate(BaseModel):
    full_name: str | None = None
    email: EmailStr | None = None
    employee_code: str | None = None
    designation: str | None = None
    department_id: int | None = None
    is_active: bool | None = None
    role_ids: list[int] | None = None
    password: str | None = None

    _pw = field_validator("password")(lambda cls, v: validate_password(v) if v is not None else v)


class UserOut(ORM):
    id: int
    employee_code: str
    email: EmailStr
    full_name: str
    designation: str | None
    is_active: bool
    is_superuser: bool
    department: DepartmentOut | None
    roles: list[RoleOut]
    last_login: datetime | None
    locked: bool = False


class Me(UserOut):
    permissions: list[str]


class SupplierIn(BaseModel):
    code: str
    name: str
    contact_person: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    license_no: str | None = None
    is_active: bool = True


class SupplierOut(ORM, SupplierIn):
    id: int


class CategoryOut(ORM):
    id: int
    name: str


class MaterialIn(BaseModel):
    code: str
    name: str
    category_id: int | None = None
    unit: str = "kg"
    reorder_level: float = 0
    storage_conditions: str | None = None
    shelf_life_months: int | None = None
    is_finished_product: bool = False
    is_active: bool = True


class MaterialOut(ORM):
    id: int
    code: str
    name: str
    category: CategoryOut | None
    unit: str
    reorder_level: float
    storage_conditions: str | None
    shelf_life_months: int | None
    is_finished_product: bool
    is_active: bool


class AuditOut(ORM):
    id: int
    user_id: int | None
    action: str
    entity: str
    entity_id: str | None
    old_values: dict | None
    new_values: dict | None
    timestamp: datetime
