import uuid
from typing import Optional

from sqlalchemy import Row, func, select
from sqlalchemy.orm import Session

from app.models.order import Order, OrderItem
from app.models.purchased_product import PurchasedProduct
from app.models.warranty_record import WarrantyRecord


def add(db: Session, obj) -> None:
    db.add(obj)
    db.flush()


def exists_for_order(db: Session, order_id: uuid.UUID) -> bool:
    found = db.scalar(
        select(PurchasedProduct.purchased_product_id)
        .join(OrderItem, OrderItem.order_item_id == PurchasedProduct.order_item_id)
        .where(OrderItem.order_id == order_id)
        .limit(1)
    )
    return found is not None


def _purchase_rows():
    """Each row: (PurchasedProduct, product name, sku, order number)."""
    return (
        select(PurchasedProduct, OrderItem.product_name_snapshot, OrderItem.sku_snapshot, Order.order_number)
        .join(OrderItem, OrderItem.order_item_id == PurchasedProduct.order_item_id)
        .join(Order, Order.order_id == OrderItem.order_id)
    )


def list_for_customer(db: Session, customer_id: uuid.UUID, page: int, page_size: int) -> tuple[list[Row], int]:
    base = _purchase_rows().where(PurchasedProduct.customer_id == customer_id)
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(PurchasedProduct.purchased_product_id).subquery()))
    rows = db.execute(
        base.order_by(PurchasedProduct.purchase_date.desc(), PurchasedProduct.purchased_product_id)
        .limit(page_size).offset((page - 1) * page_size)
    ).all()
    return list(rows), int(total or 0)


def get_owned(db: Session, customer_id: uuid.UUID, purchased_product_id: uuid.UUID) -> Optional[Row]:
    """The customer_id is part of the query: another customer's purchase looks exactly like a missing one."""
    return db.execute(
        _purchase_rows().where(
            PurchasedProduct.purchased_product_id == purchased_product_id,
            PurchasedProduct.customer_id == customer_id,
        )
    ).first()


def warranties_of(db: Session, purchased_product_ids: list[uuid.UUID]) -> dict[uuid.UUID, WarrantyRecord]:
    """The newest warranty of each purchase, in one query."""
    if not purchased_product_ids:
        return {}
    rows = db.scalars(
        select(WarrantyRecord)
        .where(WarrantyRecord.purchased_product_id.in_(purchased_product_ids))
        .order_by(WarrantyRecord.created_at, WarrantyRecord.warranty_id)
    )
    return {w.purchased_product_id: w for w in rows}  # later rows overwrite earlier ones, so the newest wins
