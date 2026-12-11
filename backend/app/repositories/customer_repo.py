import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer import Customer


def get_by_id(db: Session, customer_id: uuid.UUID) -> Optional[Customer]:
    return db.get(Customer, customer_id)


def get_by_email(db: Session, email: str) -> Optional[Customer]:
    return db.scalar(select(Customer).where(Customer.email == email))


def get_by_phone(db: Session, phone: str) -> Optional[Customer]:
    return db.scalar(select(Customer).where(Customer.phone == phone))


def add(db: Session, customer: Customer) -> Customer:
    db.add(customer)
    db.flush()  # assigns customer_id without committing
    return customer
