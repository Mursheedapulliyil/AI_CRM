"""Purchased products and warranties: created when an order is paid, then read and checked by the customer."""
import calendar
import uuid
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.models.order import Order
from app.models.purchased_product import PurchasedProduct
from app.models.warranty_record import WarrantyRecord
from app.repositories import order_repo, purchase_repo
from app.schemas.common import Page
from app.schemas.purchase import PurchaseOut, WarrantyCheckOut, WarrantyOut

WARRANTY_TERMS = "Standard manufacturer warranty against defects. Proof of purchase (your invoice) is required."


def _today() -> date:
    return datetime.now(timezone.utc).date()


def add_months(start: date, months: int) -> date:
    """2026-01-31 + 1 month = 2026-02-28 (the last day when the target month is shorter)."""
    year, month_index = divmod(start.month - 1 + months, 12)
    year, month = start.year + year, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


# ---------------------------------------------------------------- creating
def create_for_order(db: Session, order: Order) -> None:
    """One purchased-product record per physical unit (3 racks = 3 records), each with its own warranty.

    Safe to call twice. The caller must hold the lock on the order row.
    """
    if purchase_repo.exists_for_order(db, order.order_id):
        return
    now = datetime.now(timezone.utc)
    start = now.date()
    end = add_months(start, settings.warranty_months)
    unit_no = 0
    for item in order_repo.items_of(db, order.order_id):
        for _ in range(item.quantity):
            unit_no += 1
            purchased_id = uuid.uuid4()
            purchase_repo.add(db, PurchasedProduct(
                purchased_product_id=purchased_id, order_item_id=item.order_item_id,
                customer_id=order.customer_id, product_id=item.product_id, purchase_date=now,
            ))
            purchase_repo.add(db, WarrantyRecord(
                purchased_product_id=purchased_id,
                warranty_number=f"WAR-{order.order_number.removeprefix('ORD-')}-{unit_no:02d}",
                warranty_start_date=start, warranty_end_date=end, warranty_type="STANDARD",
                warranty_status="ACTIVE", terms=WARRANTY_TERMS,
            ))


# ----------------------------------------------------------------- reading
def _effective_status(w: WarrantyRecord) -> str:
    """The stored status is ACTIVE until someone changes it, so expiry is worked out from today's date."""
    if w.warranty_status == "VOID":
        return "VOID"
    return "EXPIRED" if w.warranty_end_date < _today() else "ACTIVE"


def _warranty_out(w: WarrantyRecord) -> WarrantyOut:
    status = _effective_status(w)
    return WarrantyOut(
        warranty_number=w.warranty_number, warranty_type=w.warranty_type, warranty_status=status,
        warranty_start_date=w.warranty_start_date, warranty_end_date=w.warranty_end_date,
        days_remaining=max((w.warranty_end_date - _today()).days, 0) if status == "ACTIVE" else 0, terms=w.terms,
    )


def my_purchases(db: Session, customer_id: uuid.UUID, page: int, page_size: int) -> Page[PurchaseOut]:
    rows, total = purchase_repo.list_for_customer(db, customer_id, page, page_size)
    warranties = purchase_repo.warranties_of(db, [r[0].purchased_product_id for r in rows])
    items = []
    for purchase, name, sku, order_number in rows:
        w = warranties.get(purchase.purchased_product_id)
        items.append(PurchaseOut(
            purchased_product_id=purchase.purchased_product_id, product_name=name, sku=sku, order_number=order_number,
            purchase_date=purchase.purchase_date, serial_number=purchase.serial_number,
            activation_status=purchase.activation_status,
            warranty_status=_effective_status(w) if w else None, warranty_end_date=w.warranty_end_date if w else None,
        ))
    return Page[PurchaseOut](items=items, total=total, page=page, page_size=page_size)


def _owned_row(db: Session, customer_id: uuid.UUID, purchased_product_id: uuid.UUID):
    row = purchase_repo.get_owned(db, customer_id, purchased_product_id)
    if row is None:
        raise NotFoundError("Purchase not found")
    return row


def my_purchase(db: Session, customer_id: uuid.UUID, purchased_product_id: uuid.UUID) -> PurchaseOut:
    purchase, name, sku, order_number = _owned_row(db, customer_id, purchased_product_id)
    w = purchase_repo.warranties_of(db, [purchase.purchased_product_id]).get(purchase.purchased_product_id)
    return PurchaseOut(
        purchased_product_id=purchase.purchased_product_id, product_name=name, sku=sku, order_number=order_number,
        purchase_date=purchase.purchase_date, serial_number=purchase.serial_number,
        activation_status=purchase.activation_status,
        warranty_status=_effective_status(w) if w else None, warranty_end_date=w.warranty_end_date if w else None,
    )


def my_warranty(db: Session, customer_id: uuid.UUID, purchased_product_id: uuid.UUID) -> WarrantyOut:
    purchase, *_ = _owned_row(db, customer_id, purchased_product_id)
    w = purchase_repo.warranties_of(db, [purchase.purchased_product_id]).get(purchase.purchased_product_id)
    if w is None:
        raise NotFoundError("No warranty is recorded for this purchase")
    return _warranty_out(w)


def check_warranty(db: Session, customer_id: uuid.UUID, purchased_product_id: uuid.UUID) -> WarrantyCheckOut:
    """Answers 'is this under warranty?' from stored records. The wording in `reason` is what the AI will repeat."""
    purchase, name, _, order_number = _owned_row(db, customer_id, purchased_product_id)
    w = purchase_repo.warranties_of(db, [purchase.purchased_product_id]).get(purchase.purchased_product_id)
    head = dict(
        purchased_product_id=purchase.purchased_product_id, product_name=name, order_number=order_number,
        purchase_date=purchase.purchase_date,
    )
    if w is None:
        return WarrantyCheckOut(**head, covered=False, warranty=None,
                                reason="No warranty is recorded for this purchase, so eligibility cannot be confirmed.")
    out = _warranty_out(w)
    if purchase.activation_status != "ACTIVE":
        return WarrantyCheckOut(**head, covered=False, warranty=out,
                                reason=f"This item is marked {purchase.activation_status.lower()}, so the warranty does not apply.")
    if out.warranty_status == "VOID":
        return WarrantyCheckOut(**head, covered=False, warranty=out, reason="The warranty for this item has been voided.")
    if out.warranty_status == "EXPIRED":
        return WarrantyCheckOut(**head, covered=False, warranty=out,
                                reason=f"The warranty expired on {out.warranty_end_date}.")
    return WarrantyCheckOut(**head, covered=True, warranty=out,
                            reason=f"Under warranty until {out.warranty_end_date} ({out.days_remaining} days left).")
