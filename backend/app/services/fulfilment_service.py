"""The single place that says what must happen once an order is really paid."""
from sqlalchemy.orm import Session

from app.models.order import Order
from app.services import invoice_service, purchase_service


def on_order_paid(db: Session, order: Order) -> None:
    """Issue the invoice and record the purchased units with their warranties.

    Call it in the SAME transaction that marks the order PAID, before db.commit(): then the order, invoice,
    purchases and warranties are saved together or not at all. Calling it twice is harmless.
    """
    invoice_service.create_for_order(db, order)
    purchase_service.create_for_order(db, order)
