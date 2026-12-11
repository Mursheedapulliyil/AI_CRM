import uuid
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class WarrantyOut(BaseModel):
    warranty_number: str
    warranty_type: Optional[str]
    warranty_status: str = Field(description="ACTIVE, EXPIRED or VOID. EXPIRED is worked out from today's date.")
    warranty_start_date: date
    warranty_end_date: date
    days_remaining: int = Field(description="0 when the warranty is not active")
    terms: Optional[str]


class PurchaseOut(BaseModel):
    purchased_product_id: uuid.UUID
    product_name: str
    sku: str
    order_number: str
    purchase_date: datetime
    serial_number: Optional[str]
    activation_status: str
    warranty_status: Optional[str]
    warranty_end_date: Optional[date]


class WarrantyCheckOut(BaseModel):
    """What the support assistant will quote: `covered` and `reason` come from stored records, never guessed."""

    purchased_product_id: uuid.UUID
    product_name: str
    order_number: str
    purchase_date: datetime
    covered: bool
    reason: str
    warranty: Optional[WarrantyOut]
