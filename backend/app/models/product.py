import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Identity, Uuid, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Product(Base):
    """The product 'family' shown on a page. Price, SKU and stock live on its variants."""

    __tablename__ = "products"
    __table_args__ = (
        Index("ix_products_is_active_category", "is_active", "category_id"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_seq: Mapped[int] = mapped_column(Integer, Identity(always=False), unique=True, nullable=False)  # counter behind PRD-0001
    category_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("categories.category_id"))
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(220), unique=True, nullable=False)
    brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("brands.brand_id"), index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    specifications: Mapped[Optional[dict]] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    @property
    def product_code(self) -> str:
        return f"PRD-{self.product_seq:04d}"


class ProductVariant(Base):
    """A sellable item, e.g. 'Storage rack - black, 3 shelves'. Orders and carts point here."""

    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="ck_product_variants_unit_price"),
        CheckConstraint("stock_quantity >= 0", name="ck_product_variants_stock_quantity"),
    )

    variant_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.product_id"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    variant_name: Mapped[Optional[str]] = mapped_column(String(200))
    options: Mapped[Optional[dict]] = mapped_column(JSONB)  # e.g. {"color": "black", "shelves": 3}
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="AED", server_default="AED")
    stock_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ProductImage(Base):
    __tablename__ = "product_images"
    __table_args__ = (
        Index("ix_product_images_product_sort", "product_id", "sort_order"),
    )

    image_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.product_id"), nullable=False
    )
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("product_variants.variant_id")
    )
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    alt_text: Mapped[Optional[str]] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

