import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.staff_user import StaffUser


def get_by_id(db: Session, staff_id: uuid.UUID) -> Optional[StaffUser]:
    return db.get(StaffUser, staff_id)


def get_by_email(db: Session, email: str) -> Optional[StaffUser]:
    return db.scalar(select(StaffUser).where(StaffUser.email == email))


def list_all(db: Session) -> list[StaffUser]:
    return list(db.scalars(select(StaffUser).order_by(StaffUser.created_at, StaffUser.full_name)))


def add(db: Session, staff: StaffUser) -> StaffUser:
    db.add(staff)
    db.flush()
    return staff
