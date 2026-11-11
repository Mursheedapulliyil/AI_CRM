from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.schemas.brand import BrandRef
from app.schemas.category import CategoryRef
from app.schemas.common import SLUG_PATTERN


class VariantCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=60)
    variant_name: Optional[str] = Field(default=None, max_length=200)
    options: Optional[dict] = None  # e.g. {"color": "black", "shelves": 3}
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency_code: str = Field(default="AED", pattern=r"^[A-Z]{3}$")
    stock_quantity: int = Field(default=0, ge=0)
    is_active: bool = True


class VariantUpdate(BaseModel):
    sku: Optional[str] = Field(default=None, min_length=1, max_length=60)
    variant_name: Optional[str] = Field(default=None, max_length=200)
    options: Optional[dict] = None
    unit_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    is_active: Optional[bool] = None


class VariantOut(BaseModel):
    """Admin view: includes the exact stock."""

    model_config = ConfigDict(from_attributes=True)

    variant_id: int
    product_id: int
    sku: str
    variant_name: Optional[str]
    options: Optional[dict]
    unit_price: Decimal
    currency_code: str
    stock_quantity: int
    is_active: bool


class VariantPublic(BaseModel):
    """Storefront view: customers see 'in stock', not the exact number."""

    model_config = ConfigDict(from_attributes=True)

    variant_id: int
    sku: str
    variant_name: Optional[str]
    options: Optional[dict]
    unit_price: Decimal
    currency_code: str
    stock_quantity: int = Field(exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def in_stock(self) -> bool:
        return self.stock_quantity > 0


class ImageCreate(BaseModel):
    image_url: str = Field(min_length=1, max_length=2000)
    alt_text: Optional[str] = Field(default=None, max_length=200)
    variant_id: Optional[int] = None
    sort_order: int = 0
    is_primary: bool = False


class ImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    image_id: int
    variant_id: Optional[int]
    image_url: str
    alt_text: Optional[str]
    sort_order: int
    is_primary: bool


class ProductCreate(BaseModel):
    product_name: str = Field(min_length=1, max_length=200)
    slug: Optional[str] = Field(default=None, max_length=220, pattern=SLUG_PATTERN)
    category_id: Optional[int] = None
    brand_id: Optional[int] = None
    description: Optional[str] = None
    specifications: Optional[dict] = None
    is_active: bool = True
    variants: list[VariantCreate] = Field(min_length=1)


class ProductUpdate(BaseModel):
    product_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    slug: Optional[str] = Field(default=None, max_length=220, pattern=SLUG_PATTERN)
    category_id: Optional[int] = None
    brand_id: Optional[int] = None
    description: Optional[str] = None
    specifications: Optional[dict] = None
    is_active: Optional[bool] = None


def product_code(product_id: int) -> str:
    return f"PRD-{product_id:04d}"


class ProductAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: int
    product_name: str
    slug: str
    category_id: Optional[int]
    brand_id: Optional[int]
    description: Optional[str]
    specifications: Optional[dict]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    variants: list[VariantOut] = []
    images: list[ImageOut] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def product_code(self) -> str:
        return product_code(self.product_id)


class ProductListItem(BaseModel):
    product_id: int
    product_name: str
    slug: str
    is_active: bool
    brand: Optional[BrandRef]
    category: Optional[CategoryRef]
    image_url: Optional[str]
    price_from: Optional[Decimal]
    currency_code: Optional[str]
    in_stock: bool
    variants_count: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def product_code(self) -> str:
        return product_code(self.product_id)


class ProductDetail(BaseModel):
    product_id: int
    product_name: str
    slug: str
    description: Optional[str]
    specifications: Optional[dict]
    brand: Optional[BrandRef]
    category: Optional[CategoryRef]
    breadcrumbs: list[CategoryRef]
    variants: list[VariantPublic]
    images: list[ImageOut]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def product_code(self) -> str:
        return product_code(self.product_id)


class StockAdjust(BaseModel):
    quantity_change: int = Field(description="Positive adds stock, negative removes it")
    reason: Literal["RESTOCK", "ADJUSTMENT", "RETURN"] = "RESTOCK"
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("quantity_change")
    @classmethod
    def not_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("quantity_change cannot be 0")
        return v


class StockOut(BaseModel):
    variant_id: int
    stock_quantity: int


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    movement_id: int
    variant_id: int
    quantity_change: int
    reason: str
    order_id: Optional[int]
    staff_id: Optional[int]
    note: Optional[str]
    created_at: datetime