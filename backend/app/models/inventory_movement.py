import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Uuid, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class InventoryMovement(Base):
    """Every stock change is recorded here, so stock levels can always be explained."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint("quantity_change <> 0", name="ck_inventory_movements_nonzero"),
        CheckConstraint(
            "reason IN ('RESTOCK','SALE','RETURN','ADJUSTMENT','CANCELLATION')",
            name="ck_inventory_movements_reason",
        ),
        Index("ix_inventory_movements_variant_created", "variant_id", "created_at"),
    )

    movement_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("product_variants.variant_id"), nullable=False
    )
    quantity_change: Mapped[int] = mapped_column(Integer, nullable=False)  # + adds stock, - removes stock
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    order_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("orders.order_id"))
    staff_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("staff_users.staff_id"))
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
