"""What the customer bought, and whether it is under warranty. Customer login required; own records only."""
import uuid

from fastapi import APIRouter, Query

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.common import Page
from app.schemas.purchase import PurchaseOut, WarrantyCheckOut, WarrantyOut
from app.services import purchase_service

router = APIRouter(tags=["Purchases & Warranty"])


@router.get("/customers/me/purchases", response_model=Page[PurchaseOut])
def my_purchases(
    customer: CurrentCustomer,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Every unit the customer has paid for, newest first, with its warranty end date."""
    return purchase_service.my_purchases(db, customer.customer_id, page, page_size)


@router.get("/purchases/{purchased_product_id}", response_model=PurchaseOut)
def my_purchase(purchased_product_id: uuid.UUID, customer: CurrentCustomer, db: DbSession):
    return purchase_service.my_purchase(db, customer.customer_id, purchased_product_id)


@router.get("/purchases/{purchased_product_id}/warranty", response_model=WarrantyOut)
def my_warranty(purchased_product_id: uuid.UUID, customer: CurrentCustomer, db: DbSession):
    return purchase_service.my_warranty(db, customer.customer_id, purchased_product_id)


@router.get("/warranties/check", response_model=WarrantyCheckOut)
def check_warranty(purchase_id: uuid.UUID, customer: CurrentCustomer, db: DbSession):
    """Is this purchase under warranty today? Answered from stored records, with a plain-language reason."""
    return purchase_service.check_warranty(db, customer.customer_id, purchase_id)
