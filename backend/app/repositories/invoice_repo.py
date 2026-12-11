import uuid
from typing import Optional

from sqlalchemy import Row, func, select
from sqlalchemy.orm import Session

from app.models.invoice import Invoice
from app.models.order import Order


def add(db: Session, invoice: Invoice) -> Invoice:
    db.add(invoice)
    db.flush()
    return invoice


def get_by_order(db: Session, order_id: uuid.UUID) -> Optional[Invoice]:
    return db.scalar(select(Invoice).where(Invoice.order_id == order_id))


def get_owned_by_number(db: Session, customer_id: uuid.UUID, invoice_number: str) -> Optional[Invoice]:
    """The customer_id is part of the query, so someone else's invoice looks exactly like a missing one."""
    return db.scalar(select(Invoice).where(Invoice.invoice_number == invoice_number, Invoice.customer_id == customer_id))


def get_owned_for_order(db: Session, customer_id: uuid.UUID, order_number: str) -> Optional[Invoice]:
    return db.scalar(
        select(Invoice)
        .join(Order, Order.order_id == Invoice.order_id)
        .where(Order.order_number == order_number, Invoice.customer_id == customer_id)
    )


def list_for_customer(db: Session, customer_id: uuid.UUID, page: int, page_size: int) -> tuple[list[Row], int]:
    """Newest first. Each row is (Invoice, order_number)."""
    base = (
        select(Invoice, Order.order_number)
        .join(Order, Order.order_id == Invoice.order_id)
        .where(Invoice.customer_id == customer_id)
    )
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(Invoice.invoice_id).subquery()))
    rows = db.execute(base.order_by(Invoice.invoice_seq.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    return list(rows), int(total or 0)
