from datetime import datetime
from typing import Optional

from sqlalchemy import Integer, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class PurchasedProduct(Base):
    __tablename__ = "purchased_products"
    __table_args__ = (
        CheckConstraint("activation_status IN ('ACTIVE','RETURNED','REPLACED')", name="ck_purchased_products_status"),
    )

    purchased_product_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_items.order_item_id"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.customer_id"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.product_id"), nullable=False
    )
    serial_number: Mapped[Optional[str]] = mapped_column(String(120), unique=True)
    purchase_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE", server_default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
