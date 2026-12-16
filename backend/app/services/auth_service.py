import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.security import (
    create_access_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from app.models.customer import Customer
from app.models.staff_user import StaffUser
from app.repositories import customer_repo, staff_repo
from app.schemas.auth import CustomerRegister, StaffCreate, StaffUpdate, TokenOut

_WRONG_CREDENTIALS = "Incorrect email or password"


def _token_out(token: str) -> TokenOut:
    return TokenOut(access_token=token, expires_in=settings.access_token_expire_minutes * 60)


# ----------------------------------------------------------------------------
# Customers
# ----------------------------------------------------------------------------
def register_customer(db: Session, data: CustomerRegister) -> Customer:
    email = data.email.lower()
    if customer_repo.get_by_email(db, email):
        raise ConflictError("Email is already registered")
    if data.phone and customer_repo.get_by_phone(db, data.phone):
        raise ConflictError("Phone number is already registered")

    customer = Customer(
        customer_number=f"TMP-{secrets.token_hex(8)}",  # replaced below, once the counter is known
        first_name=data.first_name.strip(),
        last_name=data.last_name.strip() if data.last_name else None,
        email=email,
        phone=data.phone,
        password_hash=hash_password(data.password),
    )
    try:
        customer_repo.add(db, customer)
        customer.customer_number = f"CUS-{customer.customer_seq:06d}"
        db.commit()
    except IntegrityError:  # two people registering the same email at the same moment
        db.rollback()
        raise ConflictError("Email or phone is already registered")
    db.refresh(customer)
    return customer


def login_customer(db: Session, email: str, password: str) -> TokenOut:
    customer = customer_repo.get_by_email(db, email.strip().lower())
    password_ok = verify_password(password, customer.password_hash if customer else None)
    if customer is None or not password_ok:
        raise AuthenticationError(_WRONG_CREDENTIALS)
    if customer.customer_status != "ACTIVE":
        raise PermissionDeniedError("Account is not active")

    if password_needs_rehash(customer.password_hash):
        customer.password_hash = hash_password(password)
        db.commit()
    return _token_out(create_access_token(customer.customer_id, "customer"))


# ----------------------------------------------------------------------------
# Staff
# ----------------------------------------------------------------------------
def create_staff(db: Session, data: StaffCreate) -> StaffUser:
    email = data.email.lower()
    if staff_repo.get_by_email(db, email):
        raise ConflictError("A staff account with this email already exists")
    staff = StaffUser(
        full_name=data.full_name.strip(),
        email=email,
        password_hash=hash_password(data.password),
        role=data.role,
    )
    try:
        staff_repo.add(db, staff)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A staff account with this email already exists")
    db.refresh(staff)
    return staff


def list_staff(db: Session) -> list[StaffUser]:
    return staff_repo.list_all(db)


def update_staff(db: Session, admin: StaffUser, staff_id: uuid.UUID, data: StaffUpdate) -> StaffUser:
    """Admin changes a colleague. An admin cannot demote or disable THEMSELVES, so the shop always keeps an active admin
    (the one doing the change is an active admin, and they cannot remove their own access)."""
    staff = staff_repo.get_by_id(db, staff_id)
    if staff is None:
        raise NotFoundError("Staff account not found")
    if staff.staff_id == admin.staff_id:
        if data.role is not None and data.role != staff.role:
            raise ConflictError("You cannot change your own role. Ask another admin.")
        if data.is_active is False:
            raise ConflictError("You cannot disable your own account. Ask another admin.")
    if data.full_name is not None:
        staff.full_name = data.full_name.strip()
    if data.role is not None:
        staff.role = data.role
    if data.is_active is not None:
        staff.is_active = data.is_active
    if data.new_password is not None:
        staff.password_hash = hash_password(data.new_password)
    db.commit()
    db.refresh(staff)
    return staff


def login_staff(db: Session, email: str, password: str) -> TokenOut:
    staff = staff_repo.get_by_email(db, email.strip().lower())
    password_ok = verify_password(password, staff.password_hash if staff else None)
    if staff is None or not password_ok:
        raise AuthenticationError(_WRONG_CREDENTIALS)
    if not staff.is_active:
        raise PermissionDeniedError("Account is disabled")

    if password_needs_rehash(staff.password_hash):
        staff.password_hash = hash_password(password)
    staff.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return _token_out(create_access_token(staff.staff_id, "staff", role=staff.role))
