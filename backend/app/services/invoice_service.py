"""Invoices: created automatically once an order is verified as paid, then read by the customer."""
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.models.invoice import Invoice
from app.models.order import Order
from app.repositories import address_repo, invoice_repo, order_repo
from app.schemas.address import AddressOut
from app.schemas.common import Page
from app.schemas.invoice import InvoiceLine, InvoiceOut, InvoiceSummary, SellerOut


# ---------------------------------------------------------------- creating
def create_for_order(db: Session, order: Order) -> None:
    """Issues the invoice for a paid order. Safe to call twice: the second call does nothing.

    The caller must hold the lock on the order row (both callers do), so two requests cannot create two invoices.
    """
    if invoice_repo.get_by_order(db, order.order_id) is not None:
        return
    today = datetime.now(timezone.utc).date()
    invoice = invoice_repo.add(db, Invoice(
        invoice_number=f"TMP-{secrets.token_hex(8)}",  # replaced below, once the counter value is known
        order_id=order.order_id, customer_id=order.customer_id, invoice_status="ISSUED",
        issue_date=today, due_date=today,
        subtotal=order.grand_total - order.tax_total,  # amount without VAT
        tax_total=order.tax_total, grand_total=order.grand_total, currency_code=order.currency_code,
    ))
    db.refresh(invoice)
    invoice.invoice_number = f"INV-{invoice.invoice_seq:06d}"


# ----------------------------------------------------------------- reading
def _out(db: Session, invoice: Invoice) -> InvoiceOut:
    order = order_repo.get(db, invoice.order_id)
    customer = order_repo.customer_of(db, invoice.customer_id)
    billing = address_repo.get_any(db, order.billing_address_id) if order.billing_address_id else None
    return InvoiceOut(
        invoice_number=invoice.invoice_number, invoice_status=invoice.invoice_status, issue_date=invoice.issue_date,
        order_number=order.order_number, grand_total=invoice.grand_total, currency_code=invoice.currency_code,
        seller=SellerOut(name=settings.company_name, address=settings.company_address, tax_number=settings.company_tax_number),
        customer_name=f"{customer.first_name} {customer.last_name or ''}".strip(), customer_email=customer.email,
        billing_address=AddressOut.model_validate(billing) if billing else None,
        items=[
            InvoiceLine(description=i.product_name_snapshot, sku=i.sku_snapshot, quantity=i.quantity,
                        unit_price=i.unit_price, line_total=i.line_total)
            for i in order_repo.items_of(db, order.order_id)
        ],
        items_total=order.subtotal, shipping_total=order.shipping_total, discount_total=order.discount_total,
        net_total=invoice.subtotal, vat_included=invoice.tax_total,
    )


def my_invoices(db: Session, customer_id: uuid.UUID, page: int, page_size: int) -> Page[InvoiceSummary]:
    rows, total = invoice_repo.list_for_customer(db, customer_id, page, page_size)
    items = [
        InvoiceSummary(
            invoice_number=inv.invoice_number, invoice_status=inv.invoice_status, issue_date=inv.issue_date,
            order_number=order_number, grand_total=inv.grand_total, currency_code=inv.currency_code,
        )
        for inv, order_number in rows
    ]
    return Page[InvoiceSummary](items=items, total=total, page=page, page_size=page_size)


def my_invoice(db: Session, customer_id: uuid.UUID, invoice_number: str) -> InvoiceOut:
    invoice = invoice_repo.get_owned_by_number(db, customer_id, invoice_number)
    if invoice is None:
        raise NotFoundError("Invoice not found")
    return _out(db, invoice)


def invoice_for_my_order(db: Session, customer_id: uuid.UUID, order_number: str) -> InvoiceOut:
    invoice = invoice_repo.get_owned_for_order(db, customer_id, order_number)
    if invoice is None:
        # Same answer for "no such order", "not your order" and "not paid yet": nothing leaks.
        raise NotFoundError("No invoice for this order. An invoice is issued only after payment is received.")
    return _out(db, invoice)
