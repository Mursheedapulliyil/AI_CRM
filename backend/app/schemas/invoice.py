import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.address import AddressOut


class SellerOut(BaseModel):
    name: str
    address: str
    tax_number: str


class InvoiceLine(BaseModel):
    description: str
    sku: str
    quantity: int
    unit_price: Decimal = Field(description="Price of one unit, VAT included")
    line_total: Decimal


class InvoiceSummary(BaseModel):
    invoice_number: str
    invoice_status: str
    issue_date: Optional[date]
    order_number: str
    grand_total: Decimal
    currency_code: str


class InvoiceOut(InvoiceSummary):
    seller: SellerOut
    customer_name: str
    customer_email: Optional[str]
    billing_address: Optional[AddressOut]
    items: list[InvoiceLine]
    items_total: Decimal = Field(description="All items, VAT included")
    shipping_total: Decimal
    discount_total: Decimal
    net_total: Decimal = Field(description="grand_total minus the VAT part")
    vat_included: Decimal = Field(description="The VAT part already inside grand_total")
