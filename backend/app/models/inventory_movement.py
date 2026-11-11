from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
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

    movement_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    variant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("product_variants.variant_id"), nullable=False
    )
    quantity_change: Mapped[int] = mapped_column(Integer, nullable=False)  # + adds stock, - removes stock
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    order_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("orders.order_id"))
    staff_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("staff_users.staff_id"))
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
