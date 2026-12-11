from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

import uuid
from pydantic import BaseModel, Field

from app.schemas.address import AddressOut

OrderStatus = Literal[
    "PENDING_CONFIRMATION", "CONFIRMED", "PAYMENT_PENDING", "PAID", "PROCESSING", "SHIPPED", "COMPLETED", "CANCELLED"
]


class CheckoutIn(BaseModel):
    shipping_address_id: uuid.UUID
    billing_address_id: Optional[uuid.UUID] = Field(default=None, description="Leave out to use the shipping address")
    payment_method: Literal["CARD", "COD"] = Field(description="CARD = pay online, COD = cash on delivery")

class PaymentLinkOut(BaseModel):
    order_number: str
    payment_url: str = Field(description="Send the customer to this Stripe page to pay by card")
    expires_at: datetime
    
class OrderItemOut(BaseModel):
    order_item_id: uuid.UUID
    product_name: str
    sku: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class StatusEvent(BaseModel):
    status: str
    created_at: datetime


class OrderSummary(BaseModel):
    order_number: str
    order_date: datetime
    order_status: str
    payment_status: str
    payment_method: Optional[str]
    item_count: int
    grand_total: Decimal
    currency_code: str


class OrderDetail(OrderSummary):
    items: list[OrderItemOut]
    subtotal: Decimal = Field(description="Items total, VAT included")
    shipping_total: Decimal
    discount_total: Decimal
    vat_included: Decimal = Field(description="The VAT part already inside the total")
    shipping_address: Optional[AddressOut]
    billing_address: Optional[AddressOut]
    history: list[StatusEvent]


# ---------------------------------------------------------------- staff
class StatusChangeIn(BaseModel):
    new_status: OrderStatus
    note: Optional[str] = Field(default=None, max_length=500)


class CustomerBrief(BaseModel):
    customer_id: uuid.UUID
    customer_number: str
    name: str
    email: Optional[str]
    phone: Optional[str]


class PaymentBrief(BaseModel):
    payment_id: uuid.UUID
    provider: str
    payment_method: Optional[str]
    payment_status: str
    amount: Decimal
    created_at: datetime


class StaffStatusEvent(StatusEvent):
    changed_by_staff_id: Optional[uuid.UUID]
    note: Optional[str]


class AdminOrderSummary(OrderSummary):
    order_id: uuid.UUID
    customer_number: str
    customer_name: str


class AdminOrderDetail(OrderDetail):
    order_id: uuid.UUID
    customer: CustomerBrief
    payments: list[PaymentBrief]
    history: list[StaffStatusEvent]  # type: ignore[assignment]
