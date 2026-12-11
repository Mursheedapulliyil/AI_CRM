"""Invoices. Customer login required; a customer only ever sees their own invoices."""
from fastapi import APIRouter, Query

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.common import Page
from app.schemas.invoice import InvoiceOut, InvoiceSummary
from app.services import invoice_service

router = APIRouter(tags=["Invoices"])


@router.get("/invoices", response_model=Page[InvoiceSummary])
def my_invoices(
    customer: CurrentCustomer,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return invoice_service.my_invoices(db, customer.customer_id, page, page_size)


@router.get("/invoices/{invoice_number}", response_model=InvoiceOut)
def my_invoice(invoice_number: str, customer: CurrentCustomer, db: DbSession):
    return invoice_service.my_invoice(db, customer.customer_id, invoice_number)


@router.get("/orders/{order_number}/invoice", response_model=InvoiceOut)
def invoice_for_order(order_number: str, customer: CurrentCustomer, db: DbSession):
    """The invoice exists only after the payment has been verified."""
    return invoice_service.invoice_for_my_order(db, customer.customer_id, order_number)
