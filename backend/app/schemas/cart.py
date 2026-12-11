import uuid
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

MAX_PER_LINE = 50


class CartItemAdd(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=MAX_PER_LINE)


class CartItemUpdate(BaseModel):
    quantity: int = Field(ge=1, le=MAX_PER_LINE)


class CartItemOut(BaseModel):
    cart_item_id: uuid.UUID
    variant_id: uuid.UUID
    product_name: str
    product_slug: str
    sku: str
    variant_name: Optional[str]
    image_url: Optional[str]
    unit_price: Decimal
    currency_code: str
    quantity: int
    line_total: Decimal
    issue: Optional[str] = Field(
        default=None, description="Set when this line cannot be bought as it is (unavailable, out of stock, low stock)"
    )


class CartOut(BaseModel):
    items: list[CartItemOut]
    item_count: int = Field(description="Total pieces in the cart")
    subtotal: Decimal
    currency_code: str
    has_issues: bool = Field(description="True if any line has an issue. Checkout will refuse until fixed.")
