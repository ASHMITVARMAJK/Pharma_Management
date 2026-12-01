from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.inventory import now


class Document(Base):
    """Controlled document (SOP, manufacturing / quality / regulatory record...).
    category: SOP | Manufacturing | Quality | Regulatory | Inspection | Training | Other
    confidentiality: general | restricted (restricted needs the docs:restricted permission)"""
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_number: Mapped[str | None] = mapped_column(String(30), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    confidentiality: Mapped[str] = mapped_column(String(12), default="general")
    description: Mapped[str | None] = mapped_column(String(500))
    authority: Mapped[str | None] = mapped_column(String(150))  # regulator / inspecting body (regulatory records, inspections)
    reference_no: Mapped[str | None] = mapped_column(String(80))  # licence / inspection / submission reference
    valid_until: Mapped[date | None] = mapped_column(Date, index=True)  # licence expiry / next review / response due
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    versions: Mapped[list["DocumentVersion"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="DocumentVersion.version_no")


class DocumentVersion(Base):
    """status: draft -> in_review -> approved | rejected; approved versions become superseded by newer approvals."""
    __tablename__ = "document_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    version_no: Mapped[int]
    file_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(80))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    change_summary: Mapped[str | None] = mapped_column(String(500))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comment: Mapped[str | None] = mapped_column(String(500))
    effective_date: Mapped[date | None] = mapped_column(Date)


class TrainingRecord(Base):
    """An employee was trained on / acknowledged a specific approved document version."""
    __tablename__ = "training_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id"))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    notes: Mapped[str | None] = mapped_column(String(300))


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))
