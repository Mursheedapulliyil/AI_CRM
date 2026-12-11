import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Row, func, or_, select
from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.order import Order, OrderItem
from app.models.purchased_product import PurchasedProduct
from app.models.ticket import SupportTicket, TicketMessage, TicketUpdate
from app.models.warranty_record import WarrantyRecord


def add(db: Session, obj):
    db.add(obj)
    db.flush()
    return obj


def lock_by_number(db: Session, ticket_number: str, customer_id: Optional[uuid.UUID] = None) -> Optional[SupportTicket]:
    """Finds the ticket and locks its row, so two people changing it at once cannot clash.

    Pass customer_id for a customer: someone else's ticket then looks exactly like a missing one.
    """
    stmt = select(SupportTicket).where(SupportTicket.ticket_number == ticket_number)
    if customer_id is not None:
        stmt = stmt.where(SupportTicket.customer_id == customer_id)
    return db.scalar(stmt.with_for_update())


def _rows():
    """Each row: (ticket, customer, product name, order number, warranty number). The last three can be empty."""
    return (
        select(SupportTicket, Customer, OrderItem.product_name_snapshot, Order.order_number, WarrantyRecord.warranty_number)
        .join(Customer, Customer.customer_id == SupportTicket.customer_id)
        .outerjoin(PurchasedProduct, PurchasedProduct.purchased_product_id == SupportTicket.purchased_product_id)
        .outerjoin(OrderItem, OrderItem.order_item_id == PurchasedProduct.order_item_id)
        .outerjoin(Order, Order.order_id == SupportTicket.order_id)
        .outerjoin(WarrantyRecord, WarrantyRecord.warranty_id == SupportTicket.warranty_id)
    )


def get_row(db: Session, ticket_number: str, customer_id: Optional[uuid.UUID] = None) -> Optional[Row]:
    stmt = _rows().where(SupportTicket.ticket_number == ticket_number)
    if customer_id is not None:
        stmt = stmt.where(SupportTicket.customer_id == customer_id)
    return db.execute(stmt).first()


def find_recent_duplicate(
    db: Session, customer_id: uuid.UUID, purchased_product_id: Optional[uuid.UUID], subject: str, description: str, since: datetime,
) -> Optional[SupportTicket]:
    """The same complaint sent again a moment later (double click, retry): return the first ticket instead of a second one."""
    same_item = (
        SupportTicket.purchased_product_id.is_(None) if purchased_product_id is None
        else SupportTicket.purchased_product_id == purchased_product_id
    )
    return db.scalar(
        select(SupportTicket).where(
            SupportTicket.customer_id == customer_id, same_item, SupportTicket.subject == subject,
            SupportTicket.description == description, SupportTicket.ticket_status != "CLOSED",
            SupportTicket.created_at >= since,
        ).order_by(SupportTicket.created_at).limit(1)
    )


def list_rows(
    db: Session, *, customer_id: Optional[uuid.UUID] = None, status: Optional[str] = None, priority: Optional[str] = None,
    q: Optional[str] = None, page: int = 1, page_size: int = 20,
) -> tuple[list[Row], int]:
    conditions = []
    if customer_id is not None:
        conditions.append(SupportTicket.customer_id == customer_id)
    if status:
        conditions.append(SupportTicket.ticket_status == status)
    if priority:
        conditions.append(SupportTicket.priority == priority)
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(or_(
            SupportTicket.ticket_number.ilike(pattern, escape="\\"),
            SupportTicket.subject.ilike(pattern, escape="\\"),
            Customer.email.ilike(pattern, escape="\\"),
            Customer.customer_number.ilike(pattern, escape="\\"),
            (Customer.first_name + " " + func.coalesce(Customer.last_name, "")).ilike(pattern, escape="\\"),
        ))
    base = _rows().where(*conditions)
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(SupportTicket.ticket_id).subquery()))
    rows = db.execute(base.order_by(SupportTicket.ticket_seq.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    return list(rows), int(total or 0)


def updates_of(db: Session, ticket_id: uuid.UUID) -> list[TicketUpdate]:
    return list(db.scalars(
        select(TicketUpdate).where(TicketUpdate.ticket_id == ticket_id).order_by(TicketUpdate.created_at, TicketUpdate.update_id)
    ))


def messages_of(db: Session, ticket_id: uuid.UUID, include_internal: bool) -> list[TicketMessage]:
    stmt = select(TicketMessage).where(TicketMessage.ticket_id == ticket_id)
    if not include_internal:
        stmt = stmt.where(TicketMessage.is_internal.is_(False))
    return list(db.scalars(stmt.order_by(TicketMessage.created_at, TicketMessage.ticket_message_id)))
