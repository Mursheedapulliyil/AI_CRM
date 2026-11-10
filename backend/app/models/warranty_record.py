import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class WarrantyRecord(Base):
    __tablename__ = "warranty_records"
    __table_args__ = (
        CheckConstraint("warranty_end_date >= warranty_start_date", name="ck_warranty_records_dates"),
        CheckConstraint("warranty_status IN ('ACTIVE','EXPIRED','VOID')", name="ck_warranty_records_status"),
    )

    warranty_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    purchased_product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchased_products.purchased_product_id"), nullable=False, index=True
    )
    warranty_number: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    warranty_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    warranty_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    warranty_type: Mapped[Optional[str]] = mapped_column(String(40))
    warranty_status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE", server_default="ACTIVE")
    terms: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())