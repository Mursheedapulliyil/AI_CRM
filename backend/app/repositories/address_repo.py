import uuid
from typing import Optional

from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from app.models.customer_address import CustomerAddress
from app.models.order import Order


def list_for_customer(db: Session, customer_id: uuid.UUID) -> list[CustomerAddress]:
    return list(
        db.scalars(
            select(CustomerAddress)
            .where(CustomerAddress.customer_id == customer_id)
            .order_by(CustomerAddress.is_default.desc(), CustomerAddress.created_at, CustomerAddress.address_id)
        )
    )


def get_owned(db: Session, customer_id: uuid.UUID, address_id: uuid.UUID) -> Optional[CustomerAddress]:
    """Only returns the address if it belongs to this customer."""
    return db.scalar(
        select(CustomerAddress).where(
            CustomerAddress.address_id == address_id, CustomerAddress.customer_id == customer_id
        )
    )


def count_of_type(db: Session, customer_id: uuid.UUID, address_type: str) -> int:
    return int(
        db.scalar(
            select(func.count()).where(
                CustomerAddress.customer_id == customer_id, CustomerAddress.address_type == address_type
            )
        )
        or 0
    )


def latest_of_type(
    db: Session, customer_id: uuid.UUID, address_type: str, exclude_id: uuid.UUID
) -> Optional[CustomerAddress]:
    return db.scalar(
        select(CustomerAddress)
        .where(
            CustomerAddress.customer_id == customer_id,
            CustomerAddress.address_type == address_type,
            CustomerAddress.address_id != exclude_id,
        )
        .order_by(CustomerAddress.created_at.desc(), CustomerAddress.address_id.desc())
        .limit(1)
    )


def clear_default(
    db: Session, customer_id: uuid.UUID, address_type: str, except_id: Optional[uuid.UUID] = None
) -> None:
    conditions = [CustomerAddress.customer_id == customer_id, CustomerAddress.address_type == address_type]
    if except_id is not None:
        conditions.append(CustomerAddress.address_id != except_id)
    db.execute(update(CustomerAddress).where(*conditions).values(is_default=False))


def add(db: Session, address: CustomerAddress) -> CustomerAddress:
    db.add(address)
    db.flush()
    return address


def delete(db: Session, address: CustomerAddress) -> None:
    db.delete(address)
    db.flush()


def used_by_order(db: Session, address_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(exists().where((Order.shipping_address_id == address_id) | (Order.billing_address_id == address_id)))
        )
    )


def get_any(db: Session, address_id: uuid.UUID) -> Optional[CustomerAddress]:
    """No owner check: only for showing an order's own addresses."""
    return db.get(CustomerAddress, address_id)
