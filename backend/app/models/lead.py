import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Identity, Integer, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint("lead_status IN ('NEW','QUALIFIED','CONVERTED','LOST')", name="ck_leads_status"),
        Index("ix_leads_customer_status", "customer_id", "lead_status"),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    lead_seq: Mapped[int] = mapped_column(Integer, Identity(always=False), unique=True, nullable=False)  # counter behind LEAD-000001
    lead_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    customer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("customers.customer_id")
    )
    contact_name: Mapped[Optional[str]] = mapped_column(String(160))
    contact_email: Mapped[Optional[str]] = mapped_column(String(255))
    contact_phone: Mapped[Optional[str]] = mapped_column(String(30))
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("products.product_id"), index=True
    )
    source: Mapped[Optional[str]] = mapped_column(String(50))
    lead_status: Mapped[str] = mapped_column(String(30), nullable=False, default="NEW", server_default="NEW")
    interest_summary: Mapped[Optional[str]] = mapped_column(Text)
    assigned_to: Mapped[Optional[str]] = mapped_column(String(100))  # the staff member following this lead up
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class LeadInteraction(Base):
    __tablename__ = "lead_interactions"
    __table_args__ = (
        Index("ix_lead_interactions_lead_created", "lead_id", "created_at"),
    )

    interaction_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leads.lead_id"), nullable=False)
    interaction_type: Mapped[str] = mapped_column(String(30), nullable=False)
    interaction_summary: Mapped[str] = mapped_column(Text, nullable=False)
    interaction_channel: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(100))  # CUSTOMER, AI_ASSISTANT, SYSTEM or STAFF:<name>
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
