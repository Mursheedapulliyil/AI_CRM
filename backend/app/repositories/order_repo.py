import uuid
from typing import Optional

from sqlalchemy import Row, func, or_, select
from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.order import Order, OrderItem, OrderStatusHistory
from app.models.payment import Payment


def add(db: Session, obj) -> None:
    db.add(obj)
    db.flush()


def get(db: Session, order_id: uuid.UUID, for_update: bool = False) -> Optional[Order]:
    stmt = select(Order).where(Order.order_id == order_id)
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def get_owned_by_number(db: Session, customer_id: uuid.UUID, order_number: str) -> Optional[Order]:
    return db.scalar(select(Order).where(Order.order_number == order_number, Order.customer_id == customer_id))


def items_of(db: Session, order_id: uuid.UUID) -> list[OrderItem]:
    return list(db.scalars(select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.product_name_snapshot, OrderItem.sku_snapshot)))


def history_of(db: Session, order_id: uuid.UUID) -> list[OrderStatusHistory]:
    return list(
        db.scalars(
            select(OrderStatusHistory)
            .where(OrderStatusHistory.order_id == order_id)
            .order_by(OrderStatusHistory.created_at, OrderStatusHistory.history_id)
        )
    )


def payments_of(db: Session, order_id: uuid.UUID) -> list[Payment]:
    return list(db.scalars(select(Payment).where(Payment.order_id == order_id).order_by(Payment.payment_id)))


def customer_of(db: Session, customer_id: uuid.UUID) -> Customer:
    return db.get(Customer, customer_id)


def _item_count_subquery():
    return (
        select(OrderItem.order_id.label("oid"), func.sum(OrderItem.quantity).label("item_count"))
        .group_by(OrderItem.order_id)
        .subquery()
    )


def _method_subquery():
    # first payment of each order (UUIDs cannot be compared with min(), so DISTINCT ON + created_at)
    return (
        select(Payment.order_id.label("oid"), Payment.payment_method.label("method"))
        .distinct(Payment.order_id)
        .order_by(Payment.order_id, Payment.created_at, Payment.payment_id)
        .subquery()
    )


def list_orders(
    db: Session,
    *,
    customer_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None,
    payment_status: Optional[str] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Row], int]:
    counts, methods = _item_count_subquery(), _method_subquery()
    conditions = []
    if customer_id is not None:
        conditions.append(Order.customer_id == customer_id)
    if status:
        conditions.append(Order.order_status == status)
    if payment_status:
        conditions.append(Order.payment_status == payment_status)
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(
            or_(
                Order.order_number.ilike(pattern, escape="\\"),
                Customer.email.ilike(pattern, escape="\\"),
                Customer.phone.ilike(pattern, escape="\\"),
                Customer.customer_number.ilike(pattern, escape="\\"),
                (Customer.first_name + " " + func.coalesce(Customer.last_name, "")).ilike(pattern, escape="\\"),
            )
        )
    base = (
        select(Order, Customer, func.coalesce(counts.c.item_count, 0), methods.c.method)
        .join(Customer, Customer.customer_id == Order.customer_id)
        .outerjoin(counts, counts.c.oid == Order.order_id)
        .outerjoin(methods, methods.c.oid == Order.order_id)
        .where(*conditions)
    )
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(Order.order_id).subquery()))
    rows = db.execute(
        base.order_by(Order.order_seq.desc()).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return list(rows), int(total or 0)


def item_count_and_method(db: Session, order_id: uuid.UUID) -> tuple[int, Optional[str]]:
    count = db.scalar(select(func.coalesce(func.sum(OrderItem.quantity), 0)).where(OrderItem.order_id == order_id))
    method = db.scalar(select(Payment.payment_method).where(Payment.order_id == order_id).order_by(Payment.created_at, Payment.payment_id).limit(1))
    return int(count or 0), method
